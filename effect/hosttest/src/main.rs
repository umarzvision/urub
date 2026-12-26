//! «Мини-Premiere»: загружает собранный эффект и вызывает его так же, как Premiere, — без Premiere.
//! urub-hosttest <путь к uRub.aex> [ширина высота]
use after_effects_sys::*;
use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::{CStr, c_char, c_void};
use std::ptr::{null, null_mut};
use std::time::Instant;

type Main = unsafe extern "C" fn(PF_Cmd, *mut PF_InData, *mut PF_OutData, *mut *mut PF_ParamDef, *mut PF_LayerDef, *mut c_void) -> PF_Err;
const F32: PrPixelFormat = PrPixelFormat_PrPixelFormat_BGRA_4444_32f;
const U8: PrPixelFormat = PrPixelFormat_PrPixelFormat_BGRA_4444_8u;

struct Frame {
    data: Vec<u8>,
    row: usize,
}
#[derive(Default)]
struct Host {
    params: Vec<PF_ParamDef>,
    formats: Vec<PrPixelFormat>,
    match_fmt: bool,
    fmt: PrPixelFormat,
    raw: HashMap<i32, Frame>, // кадры клипа без эффектов
    out: i32,                 // сколько кадров взято и не возвращено
    w: i32,
    h: i32,
}
thread_local! { static HOST: RefCell<Host> = RefCell::new(Host::default()); }
fn host<R>(f: impl FnOnce(&mut Host) -> R) -> R {
    HOST.with(|h| f(&mut h.borrow_mut()))
}

// ---- функции Premiere
unsafe extern "C" fn add_param(_: PF_ProgPtr, _: PF_ParamIndex, d: PF_ParamDefPtr) -> PF_Err {
    host(|h| h.params.push(unsafe { *d }));
    0
}
unsafe extern "C" fn checkout(_: PF_ProgPtr, i: PF_ParamIndex, t: A_long, step: A_long, _: A_u_long, p: *mut PF_ParamDef) -> PF_Err {
    host(|h| unsafe {
        if i != 0 {
            *p = h.params[i as usize - 1];
            return 0;
        }
        std::ptr::write_bytes(p, 0, 1);
        h.out += 1;
        let (w, hh) = (h.w, h.h);
        if let Some(f) = h.raw.get(&(t / step)) {
            (*p).u.ld = world(f, w, hh);
        }
        0
    })
}
unsafe extern "C" fn checkin(_: PF_ProgPtr, _: *mut PF_ParamDef) -> PF_Err {
    host(|h| h.out -= 1);
    0
}
unsafe extern "C" fn abort(_: PF_ProgPtr) -> PF_Err {
    0
}
unsafe extern "C" fn h_new(n: A_HandleSize) -> PF_Handle {
    let v = vec![0u64; n as usize / 8 + 2].leak();
    v[0] = n as u64;
    Box::into_raw(Box::new(unsafe { v.as_mut_ptr().add(1) } as *mut c_void)) as PF_Handle
}
unsafe extern "C" fn h_lock(h: PF_Handle) -> *mut c_void {
    unsafe { *(h as *mut *mut c_void) }
}
unsafe extern "C" fn h_unlock(_: PF_Handle) {}
unsafe extern "C" fn h_free(_: PF_Handle) {}
unsafe extern "C" fn h_size(h: PF_Handle) -> A_HandleSize {
    unsafe { *(*(h as *mut *mut u64)).sub(1) as A_HandleSize }
}
unsafe extern "C" fn f_add(_: PF_ProgPtr, f: PrPixelFormat) -> PF_Err {
    host(|h| h.formats.push(f));
    0
}
unsafe extern "C" fn f_clear(_: PF_ProgPtr) -> PF_Err {
    host(|h| h.formats.clear());
    0
}
unsafe extern "C" fn f_get(_: *mut PF_EffectWorld, f: *mut PrPixelFormat) -> PF_Err {
    unsafe { *f = host(|h| h.fmt) };
    0
}
unsafe extern "C" fn want(_: PF_ProgPtr) -> PF_Err {
    host(|h| h.match_fmt = true);
    0
}
unsafe extern "C" fn acquire(n: *const c_char, v: int32, out: *mut *const c_void) -> SPErr {
    let n = unsafe { CStr::from_ptr(n) }.to_str().unwrap();
    let p: *const c_void = match (n, v) {
        ("PF Handle Suite", _) => Box::leak(Box::new(PF_HandleSuite1 {
            host_new_handle: Some(h_new),
            host_lock_handle: Some(h_lock),
            host_unlock_handle: Some(h_unlock),
            host_dispose_handle: Some(h_free),
            host_get_handle_size: Some(h_size),
            host_resize_handle: None,
        })) as *const _ as _,
        ("PF Pixel Format Suite", 1) => {
            let s: &mut PF_PixelFormatSuite1 = Box::leak(Box::new(unsafe { std::mem::zeroed() }));
            s.AddSupportedPixelFormat = Some(f_add);
            s.ClearSupportedPixelFormats = Some(f_clear);
            s.GetPixelFormat = Some(f_get);
            s as *const _ as _
        }
        // как в старых Premiere: только версия 5
        ("PF Utility Suite", 5) => {
            let s: &mut PF_UtilitySuite4 = Box::leak(Box::new(unsafe { std::mem::zeroed() }));
            s.EffectWantsCheckedOutFramesToMatchRenderPixelFormat = Some(want);
            s as *const _ as _
        }
        _ => null(),
    };
    if p.is_null() {
        return 1;
    }
    unsafe { *out = p };
    0
}
unsafe extern "C" fn release(_: *const c_char, _: int32) -> SPErr {
    0
}

fn world(f: &Frame, w: i32, h: i32) -> PF_LayerDef {
    let mut l: PF_LayerDef = unsafe { std::mem::zeroed() };
    l.data = f.data.as_ptr() as *mut _;
    l.rowbytes = f.row as _;
    l.width = w as _;
    l.height = h as _;
    l
}

// ---- картинка: едущая фактура, предметы, ровная стена
fn scene(i: i32, x: i32, y: i32, w: i32, h: i32) -> [f32; 3] {
    let (u, v) = (x as f32 / h as f32, y as f32 / h as f32);
    let m = u + i as f32 * 0.006;
    let mut c = [0.20 + 0.15 * v, 0.22 + 0.12 * v, 0.26 + 0.1 * u * h as f32 / w as f32];
    if v > 0.55 {
        let t = 0.10 * ((m * 90.0).sin() * (v * 70.0).sin()) + 0.06 * (m * 37.0 + v * 51.0).sin();
        c = [0.35 + t, 0.42 + t, 0.40 + t * 0.7];
    }
    let (dx, dy) = (u - 0.5 - i as f32 * 0.012, v - 0.3);
    if dx * dx + dy * dy < 0.012 {
        c = [0.15, 0.25, 0.75];
    }
    c
}
struct Rng(u64);
impl Rng {
    fn n(&mut self) -> f32 {
        let mut s = 0.0;
        for _ in 0..4 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            s += (self.0 >> 40) as f32 / 16777216.0;
        }
        (s - 2.0) * 1.732
    }
}
fn frame(i: i32, w: i32, h: i32, noise: f32, fmt: PrPixelFormat, pad: usize, gain: f32) -> Frame {
    let mut r = Rng(0x9E3779B97F4A7C15 ^ (i as u64 + 1).wrapping_mul(0xD1B54A32D192ED03));
    let bpp = if fmt == F32 { 16 } else { 4 };
    let row = w as usize * bpp + pad;
    let mut d = vec![0u8; row * h as usize];
    for y in 0..h {
        for x in 0..w {
            let c = scene(i, x, y, w, h);
            let q = y as usize * row + x as usize * bpp;
            for k in 0..3 {
                let v = (c[k] + if noise > 0.0 { r.n() * noise } else { 0.0 }) * gain;
                if fmt == F32 { d[q + k * 4..q + k * 4 + 4].copy_from_slice(&v.to_ne_bytes()) } else { d[q + k] = (v * 255.0 + 0.5).clamp(0.0, 255.0) as u8 }
            }
            if fmt == F32 { d[q + 12..q + 16].copy_from_slice(&1f32.to_ne_bytes()) } else { d[q + 3] = 255 }
        }
    }
    Frame { data: d, row }
}
fn psnr(a: &Frame, b: &Frame, w: i32, h: i32, fmt: PrPixelFormat) -> f32 {
    let mut s = 0.0f64;
    let bpp = if fmt == F32 { 16 } else { 4 };
    for y in 0..h as usize {
        for x in 0..w as usize {
            for k in 0..3 {
                let g = |f: &Frame| {
                    let q = y * f.row + x * bpp;
                    if fmt == F32 { f32::from_ne_bytes(f.data[q + k * 4..q + k * 4 + 4].try_into().unwrap()) } else { f.data[q + k] as f32 / 255.0 }
                };
                s += ((g(a) - g(b)) as f64).powi(2);
            }
        }
    }
    -10.0 * ((s / (w as f64 * h as f64 * 3.0)).log10()) as f32
}

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (w, h) = (a.get(2).map(|v| v.parse().unwrap()).unwrap_or(960), a.get(3).map(|v| v.parse().unwrap()).unwrap_or(540));
    let lib = unsafe { libloading::Library::new(std::path::absolute(&a[1]).unwrap()) }.expect("плагин не загрузился");
    let run: libloading::Symbol<Main> = unsafe { lib.get(b"EffectMain") }.expect("нет EffectMain");
    let _: libloading::Symbol<*const c_void> = unsafe { lib.get(b"PluginDataEntryFunction2") }.expect("нет PluginDataEntryFunction2");

    let mut basic: SPBasicSuite = unsafe { std::mem::zeroed() };
    basic.AcquireSuite = Some(acquire);
    basic.ReleaseSuite = Some(release);
    let mut d: PF_InData = unsafe { std::mem::zeroed() };
    d.inter.add_param = Some(add_param);
    d.inter.checkout_param = Some(checkout);
    d.inter.checkin_param = Some(checkin);
    d.inter.abort = Some(abort);
    d.appl_id = i32::from_be_bytes(*b"PrMr") as _;
    d.version.major = 13;
    d.version.minor = 4;
    d.pica_basicP = &mut basic;
    (d.width, d.height, d.time_step, d.time_scale) = (w as _, h as _, 1, 25);
    let mut o: PF_OutData = unsafe { std::mem::zeroed() };
    let call = |c: u32, d: &mut PF_InData, o: &mut PF_OutData, p: *mut *mut PF_ParamDef, l: *mut PF_LayerDef| {
        let e = unsafe { run(c as _, d, o, p, l, null_mut()) };
        assert_eq!(e, 0, "команда {c} вернула ошибку {e}: {}", unsafe { CStr::from_ptr(o.return_msg.as_ptr()) }.to_string_lossy());
        assert_eq!(o.return_msg[0], 0, "сообщение: {}", unsafe { CStr::from_ptr(o.return_msg.as_ptr()) }.to_string_lossy());
    };
    call(PF_Cmd_GLOBAL_SETUP as _, &mut d, &mut o, null_mut(), null_mut());
    d.global_data = o.global_data;
    host(|h| assert!(h.formats == [F32, U8] && h.match_fmt, "форматы кадра не заявлены"));
    assert_eq!(o.out_flags as u32 & 2, 2, "нет флага соседних кадров");
    call(PF_Cmd_PARAMS_SETUP as _, &mut d, &mut o, null_mut(), null_mut());
    let names: Vec<String> = host(|h| h.params.iter().map(|p| unsafe { CStr::from_ptr(p.name_do_not_use_directly.as_ptr()) }.to_string_lossy().into_owned()).collect());
    println!("параметры: {names:?}");
    assert_eq!(names.len(), 8);
    assert_eq!(o.num_params, 9);
    d.num_params = 9;

    // имя: (формат, набивка строк, эффекты до uRub, вид, скорость, время 0..100, минимальный выигрыш)
    let mut render = |t: i32, fmt: PrPixelFormat, pad: usize, gain: f32, set: &[(usize, f64)], noise: f32| -> (Frame, Frame, Frame, f32) {
        let clean = frame(t, w, h, 0.0, fmt, 0, gain);
        let input = frame(t, w, h, noise, fmt, pad, gain);
        host(|hh| {
            (hh.fmt, hh.w, hh.h) = (fmt, w, h);
            hh.raw = (t - 3..=t + 3).filter(|i| (0..8).contains(i)).map(|i| (i, frame(i, w, h, noise, fmt, pad, 1.0))).collect();
        });
        let mut ps: Vec<PF_ParamDef> = vec![unsafe { std::mem::zeroed() }];
        ps[0].u.ld = world(&input, w, h);
        ps.extend(host(|h| h.params.clone()));
        for &(i, v) in set {
            match i {
                3 | 7 => ps[i].u.pd.value = v as _,
                8 => ps[i].u.bd.value = v as _,
                _ => ps[i].u.fs_d.value = v,
            }
        }
        let mut pp: Vec<*mut PF_ParamDef> = ps.iter_mut().map(|p| p as *mut _).collect();
        let res = frame(0, w, h, 0.0, fmt, pad * 2, 0.0);
        let mut l = world(&res, w, h);
        d.current_time = t as _;
        let t0 = Instant::now();
        call(PF_Cmd_RENDER as _, &mut d, &mut o, pp.as_mut_ptr(), &mut l);
        let ms = t0.elapsed().as_secs_f32() * 1000.0;
        host(|h| assert_eq!(h.out, 0, "кадры не возвращены Premiere"));
        (clean, input, res, ms)
    };
    let mut check = |name: &str, t: i32, fmt: PrPixelFormat, pad: usize, gain: f32, set: &[(usize, f64)], want: f32| {
        let (c, i, r, ms) = render(t, fmt, pad, gain, set, 0.035);
        let (x, y) = (psnr(&i, &c, w, h, fmt), psnr(&r, &c, w, h, fmt));
        println!("{name}: {x:.1} -> {y:.1} дБ, {ms:.0} мс");
        assert!(y - x >= want, "{name}: выигрыш {:.1} меньше {want}", y - x);
        r
    };
    let plain = [(6, 0.0)];
    check("первый кадр (запуск видеокарты)", 3, U8, 0, 1.0, &plain, 6.0);
    check("8 бит", 4, U8, 0, 1.0, &plain, 6.0);
    check("32 бита, строки с набивкой", 4, F32, 64, 1.0, &plain, 6.0);
    check("начало клипа", 0, U8, 0, 1.0, &plain, 4.0);
    check("±3 кадра", 4, U8, 0, 1.0, &[(6, 0.0), (3, 3.0)], 6.0);
    check("без соседних кадров", 4, U8, 0, 1.0, &[(6, 0.0), (2, 0.0)], 3.0);
    check("до uRub стоит другой эффект", 4, U8, 0, 1.25, &plain, 3.0);
    let r = check("сила 0", 4, U8, 0, 1.0, &[(1, 0.0), (6, 0.0)], -0.01);
    let (_, i, _, _) = render(4, U8, 0, 1.0, &[(1, 0.0), (6, 0.0)], 0.035);
    assert!(r.data == i.data, "сила 0 должна отдавать исходный кадр");
    let (c, _, r, _) = render(4, U8, 0, 1.0, &plain, 0.0);
    let v = psnr(&r, &c, w, h, U8);
    println!("чистое видео: {v:.1} дБ");
    assert!(v > 42.0);
    let dir = std::env::var("URUB_SHOTS").ok();
    for (n, v) in [("noise", 2.0), ("split", 3.0)] {
        let (_, _, r, _) = render(4, U8, 0, 1.0, &[(7, v), (8, 1.0)], 0.035);
        if let Some(d) = &dir {
            std::fs::write(format!("{d}/{n}_{w}x{h}.raw"), &r.data).unwrap();
        }
    }
    let mut ms: Vec<f32> = (0..6).map(|t| render(t, U8, 0, 1.0, &plain, 0.035).3).collect();
    ms.sort_by(|a, b| a.total_cmp(b));
    println!("{w}x{h}: обычно {:.0} мс на кадр", ms[3]);
    call(PF_Cmd_GLOBAL_SETDOWN as _, &mut d, &mut o, null_mut(), null_mut());
    drop(lib);
    println!("Все проверки эффекта пройдены");
}
