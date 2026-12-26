//! uRub Denoise — эффект для Premiere Pro. Связывает Premiere с движком urub-engine.
//! Правило: что бы ни случилось внутри, Premiere получает кадр (в худшем случае исходный) и не падает.

use after_effects as ae;
use std::sync::Mutex;
use std::time::Instant;
use urub_engine::{Engine, Fmt, Image, Info, Settings, View};

mod log;
mod text;

#[derive(Eq, PartialEq, Hash, Clone, Copy, Debug)]
enum Params {
    Strength,
    Temporal,
    Frames,
    Spatial,
    Color,
    Sharpen,
    View,
    Stats,
}

#[derive(Default)]
struct Plugin {}

ae::define_effect!(Plugin, (), Params);

struct State {
    engine: Option<Engine>,
    fails: u32,
    retry: Option<Instant>,
    frames: u64,
    ms: f32,
}
static STATE: Mutex<State> = Mutex::new(State { engine: None, fails: 0, retry: None, frames: 0, ms: 0.0 });

fn slider(p: &mut ae::Parameters<Params>, id: Params, name: &str, max: f32, def: f64) -> Result<(), ae::Error> {
    p.add(
        id,
        name,
        ae::FloatSliderDef::setup(|f| {
            f.set_valid_min(0.0);
            f.set_slider_min(0.0);
            f.set_valid_max(max);
            f.set_slider_max(max);
            f.set_value(def);
            f.set_default(def);
            f.set_precision(0);
            f.set_display_flags(ae::ValueDisplayFlag::PERCENT);
        }),
    )
}

fn popup(p: &mut ae::Parameters<Params>, id: Params, name: &str, list: &[&str], def: i32) -> Result<(), ae::Error> {
    p.add(
        id,
        name,
        ae::PopupDef::setup(|f| {
            f.set_options(list);
            f.set_value(def);
            f.set_default(def);
        }),
    )
}

impl AdobePluginGlobal for Plugin {
    fn params_setup(&self, p: &mut ae::Parameters<Params>, _: ae::InData, _: ae::OutData) -> Result<(), ae::Error> {
        slider(p, Params::Strength, "Strength", 200.0, 100.0)?;
        slider(p, Params::Temporal, "Neighbour frames", 100.0, 80.0)?;
        popup(p, Params::Frames, "Frames each side", &["1", "2", "3"], 2)?;
        slider(p, Params::Spatial, "Inside frame", 100.0, 50.0)?;
        slider(p, Params::Color, "Color noise", 200.0, 100.0)?;
        slider(p, Params::Sharpen, "Sharpness", 100.0, 15.0)?;
        popup(p, Params::View, "View", &["Result", "Removed noise", "Before / After"], 1)?;
        p.add(
            Params::Stats,
            "Show speed",
            ae::CheckBoxDef::setup(|f| {
                f.set_default(false);
                f.set_value(false);
            }),
        )
    }

    fn handle_command(&mut self, cmd: ae::Command, in_data: ae::InData, mut out_data: ae::OutData, params: &mut ae::Parameters<Params>) -> Result<(), ae::Error> {
        match cmd {
            ae::Command::About => out_data.set_return_msg("uRub Denoise 3.0 beta\ruMarz, Dushanbe"),
            ae::Command::GlobalSetup => {
                if in_data.is_premiere() {
                    host_setup(&in_data);
                }
            }
            ae::Command::GlobalSetdown => {
                let mut s = STATE.lock().unwrap_or_else(|p| p.into_inner());
                s.engine = None;
            }
            ae::Command::Render { in_layer, mut out_layer } => {
                let f = |p: Params| -> Result<f32, ae::Error> { Ok(params.get(p)?.as_float_slider()?.value() as f32 / 100.0) };
                let set = Settings {
                    strength: f(Params::Strength)?,
                    temporal: f(Params::Temporal)?,
                    spatial: f(Params::Spatial)?,
                    color: f(Params::Color)?,
                    sharpen: f(Params::Sharpen)?,
                    view: match params.get(Params::View)?.as_popup()?.value() {
                        2 => View::Noise,
                        3 => View::Split,
                        _ => View::Result,
                    },
                };
                let radius = params.get(Params::Frames)?.as_popup()?.value().clamp(1, 3);
                let stats = params.get(Params::Stats)?.as_checkbox()?.value();
                render(&in_data, &in_layer, &mut out_layer, &set, radius, stats);
            }
            _ => {}
        }
        Ok(())
    }
}

/// Сообщить Premiere, какие форматы понимаем, и попросить соседние кадры в том же формате.
fn host_setup(d: &ae::InData) {
    if let Ok(s) = ae::pf::suites::PixelFormat::new() {
        let _ = s.clear_supported_pixel_formats(d.effect_ref());
        for f in [ae::pr::PixelFormat::Bgra4444_32f, ae::pr::PixelFormat::Bgra4444_8u] {
            let _ = s.add_supported_pixel_format(d.effect_ref(), f);
        }
    }
    // номер версии набора у разных Premiere разный, а нужная функция есть с 4-й
    unsafe {
        let b = d.pica_basic_suite_ptr();
        if b.is_null() {
            return;
        }
        let (Some(get), Some(rel)) = ((*b).AcquireSuite, (*b).ReleaseSuite) else { return };
        let name = ae::sys::kPFUtilitySuite.as_ptr() as *const std::ffi::c_char;
        for v in 4..=12 {
            let mut p: *const std::ffi::c_void = std::ptr::null();
            if get(name, v, &mut p) == 0 && !p.is_null() {
                if let Some(f) = (*(p as *const ae::sys::PF_UtilitySuite4)).EffectWantsCheckedOutFramesToMatchRenderPixelFormat {
                    f((*d.as_ptr()).effect_ref);
                }
                rel(name, v);
                break;
            }
        }
    }
}

fn format(l: &ae::Layer, premiere: bool) -> Option<Fmt> {
    if !premiere {
        return (l.bit_depth() == 8).then_some(Fmt::Argb8);
    }
    match l.pr_pixel_format() {
        Ok(ae::pr::PixelFormat::Bgra4444_32f) => Some(Fmt::Bgra32f),
        Ok(ae::pr::PixelFormat::Bgra4444_8u) => Some(Fmt::Bgra8),
        Ok(ae::pr::PixelFormat::Argb4444_8u) => Some(Fmt::Argb8),
        _ => None,
    }
}

fn image(p: *const ae::sys::PF_LayerDef, fmt: Fmt) -> Option<Image> {
    let l = unsafe { &*p };
    if l.data.is_null() || l.width < 1 || l.height < 1 || (l.rowbytes.unsigned_abs() as usize) < l.width as usize * fmt.bytes() {
        return None;
    }
    Some(Image { data: l.data as *const u8, row_bytes: l.rowbytes as isize, w: l.width as u32, h: l.height as u32, fmt })
}

/// Соседние кадры, взятые у Premiere. Возвращаем их обратно при любом исходе.
struct Held {
    d: ae::InData,
    list: Vec<Box<ae::sys::PF_ParamDef>>,
}
impl Held {
    fn take(&mut self, step: i32, fmt: Fmt, premiere: bool) -> Option<Image> {
        let d = &self.d;
        let t = d.current_time() + step * d.time_step();
        let p = d.interact().checkout_param(0, t, d.time_step(), d.time_scale()).ok()?;
        self.list.push(Box::new(p));
        let l = unsafe { &mut self.list.last_mut()?.u.ld as *mut ae::sys::PF_LayerDef };
        if unsafe { (*l).data.is_null() } {
            return None;
        }
        let f = format(&ae::Layer::from_raw(l, self.d, None), premiere)?;
        if f != fmt { None } else { image(l, f) }
    }
}
impl Drop for Held {
    fn drop(&mut self) {
        for p in &self.list {
            let _ = self.d.interact().checkin_param(p);
        }
    }
}

/// Совпадает ли кадр на входе эффекта с «сырым» кадром клипа. Если до uRub стоят другие эффекты
/// (Lumetri и т. п.), соседние кадры приходят без них, и усреднять их с нашим нельзя.
fn same(a: &Image, b: &Image) -> bool {
    if a.w != b.w || a.h != b.h || a.fmt != b.fmt {
        return false;
    }
    let (mut s, mut n) = (0.0f64, 0u32);
    for y in (0..a.h).step_by((a.h / 60).max(1) as usize) {
        let (x, z) = unsafe { (a.row(y), b.row(y)) };
        if a.fmt == Fmt::Bgra32f {
            let g = |r: &[u8], i: usize| f32::from_ne_bytes(r[i * 4..i * 4 + 4].try_into().unwrap()) as f64;
            for i in (0..a.w as usize * 4).step_by(37) {
                s += (g(x, i) - g(z, i)).abs().min(1.0);
                n += 1;
            }
        } else {
            for i in (0..x.len()).step_by(37) {
                s += (x[i] as f64 - z[i] as f64).abs() / 255.0;
                n += 1;
            }
        }
    }
    s / (n.max(1) as f64) < 0.008
}

fn copy(a: &Image, out: *mut u8, row: isize) {
    for y in 0..a.h {
        unsafe {
            let r = a.row(y);
            std::ptr::copy_nonoverlapping(r.as_ptr(), out.offset(row * y as isize), r.len());
        }
    }
}

fn render(d: &ae::InData, inp: &ae::Layer, out: &mut ae::Layer, set: &Settings, radius: i32, stats: bool) {
    let premiere = d.is_premiere();
    let (Some(fi), Some(fo)) = (format(inp, premiere), format(out, premiere)) else {
        log::once("Незнакомый формат кадра");
        return;
    };
    let (Some(a), Some(o)) = (image(inp.as_ptr(), fi), image(out.as_ptr(), fo)) else { return };
    if a.w != o.w || a.h != o.h || fi != fo {
        log::once(&format!("Размер входа {}x{} {:?} не совпал с выходом {}x{} {:?}", a.w, a.h, fi, o.w, o.h, fo));
        return;
    }
    let dst = o.data as *mut u8;
    let mut held = Held { d: *d, list: vec![] };
    let mut near = vec![];
    let mut note = "";
    if set.temporal > 0.005 && set.strength > 0.005 {
        if held.take(0, fi, premiere).map(|c| same(&a, &c)).unwrap_or(false) {
            for k in 1..=radius {
                for s in [-k, k] {
                    near.extend(held.take(s, fi, premiere));
                }
            }
        } else {
            note = "Move uRub above other effects";
            log::once(&format!("Соседние кадры не взяты: перед uRub стоят другие эффекты или Premiere отдал другой кадр ({}x{} {:?}, получено {})", a.w, a.h, fi,
                held.list.first().map(|p| unsafe { format!("{}x{}", p.u.ld.width, p.u.ld.height) }).unwrap_or("ничего".into())));
        }
    }

    let mut st = STATE.lock().unwrap_or_else(|p| p.into_inner());
    let r = run(&mut st, &a, &near, set, dst, o.row_bytes);
    let mut lines = vec![];
    match r {
        Ok(i) => {
            st.fails = 0;
            st.frames += 1;
            st.ms = if st.frames <= 2 { i.ms } else { st.ms * 0.9 + i.ms * 0.1 };
            let e = st.engine.as_ref().unwrap();
            if st.frames == 1 || st.frames % 500 == 0 {
                log::write(&format!(
                    "{} | {}x{} {:?} | шум {:.2} | соседних кадров {} | {:.0} мс на кадр | кадров {} {}",
                    e.gpu.name, a.w, a.h, fi, i.level, i.neighbours, st.ms, st.frames, note
                ));
            }
            if stats {
                lines.push(format!("uRub 3.0 beta  {}", e.gpu.name));
                lines.push(format!("{}x{} {}  noise {:.1}  frames {}", a.w, a.h, if fi == Fmt::Bgra32f { "32f" } else { "8 bit" }, i.level, i.neighbours));
                lines.push(format!("{:.0} ms = {:.1} fps", st.ms, 1000.0 / st.ms.max(0.1)));
            }
            if !note.is_empty() && (stats || set.view != View::Result) {
                lines.push(note.to_string());
            }
        }
        Err(e) => {
            copy(&a, dst, o.row_bytes);
            st.fails += 1;
            if st.fails <= 5 {
                log::write(&format!("ОШИБКА: {e}"));
            }
            if st.fails > 2 {
                lines.push("uRub: GPU error, frame not cleaned".into());
                lines.push("see effect.log".into());
            }
        }
    }
    drop(st);
    if !lines.is_empty() {
        text::draw(dst, o.row_bytes, a.w, a.h, fi, &lines);
    }
}

fn run(st: &mut State, a: &Image, near: &[Image], set: &Settings, dst: *mut u8, row: isize) -> Result<Info, String> {
    if set.strength <= 0.005 && set.sharpen <= 0.005 && set.view == View::Result && st.engine.is_some() {
        copy(a, dst, row);
        return Ok(Info { ms: 0.0, ..Default::default() });
    }
    if st.engine.is_none() {
        if let Some(t) = st.retry {
            if t.elapsed().as_secs() < 5 {
                return Err("видеокарта ещё не готова".into());
            }
        }
        st.retry = Some(Instant::now());
        let e = std::panic::catch_unwind(Engine::new).map_err(panic_text)??;
        log::write(&format!("Запуск: {} за {:.0} мс{}", e.gpu.name, e.gpu.start_ms, if e.gpu.software { ", видеокарты нет, считает процессор" } else { "" }));
        st.engine = Some(e);
        st.retry = None;
    }
    let e = st.engine.as_mut().unwrap();
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| unsafe { e.render(a, near, set, dst, row) })).unwrap_or_else(|p| Err(panic_text(p)));
    if r.is_err() {
        // после сбоя открываем видеокарту заново
        let old = st.engine.take();
        let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(move || drop(old)));
    }
    r
}

fn panic_text(p: Box<dyn std::any::Any + Send>) -> String {
    p.downcast_ref::<String>().cloned().or_else(|| p.downcast_ref::<&str>().map(|s| s.to_string())).unwrap_or_else(|| "сбой".into())
}
