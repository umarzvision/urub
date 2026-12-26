//! Расчёт на видеокарте.

use crate::profile::{self, Profile, Stat, LEVELS};
use crate::{Fmt, Image, Info, Settings};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Instant;
use wgpu::*;

type Res<T> = Result<T, String>;

#[repr(C)]
#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable)]
struct P {
    size: [u32; 2],
    a: [u32; 2],
    f: [[f32; 4]; 8],
}

const USLOT: u64 = 256;
const MAX_PASSES: u64 = 512;
const CACHE: usize = 10;

macro_rules! shaders {
    ($($id:ident: $($file:literal),+;)*) => {
        #[derive(Clone, Copy, Debug)]
        enum Sh { $($id),* }
        const SHADERS: &[(&str, &str)] = &[$((stringify!($id), concat!(include_str!("common.wgsl"), $(include_str!($file)),+))),*];
    };
}
shaders! {
    Upload: "upload.wgsl";
    Half: "half.wgsl";
    Mot: "mot.wgsl";
    Grad: "grad.wgsl";
    Flow: "flow.wgsl";
    Diff: "diff.wgsl";
    Weight: "weight.wgsl";
    Fuse: "fuse.wgsl";
    Down: "down.wgsl";
    Band: "up.wgsl", "band.wgsl";
    Shrink1: "shrink1.wgsl";
    Shrink2: "up.wgsl", "shrink2.wgsl";
    Stat: "stat.wgsl";
    Compose: "compose.wgsl";
}

/// Открытая видеокарта.
pub struct Gpu {
    device: Device,
    queue: Queue,
    smp: Sampler,
    pipes: Vec<ComputePipeline>,
    err: Arc<Mutex<Option<String>>>,
    pub name: String,
    pub software: bool,
    pub start_ms: f32,
}

impl Gpu {
    pub fn open() -> Res<Gpu> {
        let t0 = Instant::now();
        let want = std::env::var("URUB_BACKEND").unwrap_or_default().to_lowercase();
        let backends = match want.as_str() {
            "dx12" => Backends::DX12,
            "vulkan" => Backends::VULKAN,
            _ => Backends::DX12 | Backends::VULKAN | Backends::METAL,
        };
        let mut d = InstanceDescriptor::new_without_display_handle();
        d.backends = backends;
        let inst = Instance::new(d);
        let mut all: Vec<Adapter> = pollster::block_on(inst.enumerate_adapters(backends));
        let rank = |a: &Adapter| {
            let i = a.get_info();
            let t = match i.device_type {
                DeviceType::DiscreteGpu => 0,
                DeviceType::IntegratedGpu => 1,
                DeviceType::VirtualGpu | DeviceType::Other => 2,
                DeviceType::Cpu => 3,
            };
            (t, if i.backend == Backend::Dx12 { 0 } else { 1 })
        };
        all.sort_by_key(rank);
        let mut last = "Видеокарта с DirectX 12, Vulkan или Metal не найдена".to_string();
        for a in all {
            match Self::with(&a, t0) {
                Ok(g) => return Ok(g),
                Err(e) => last = format!("{}: {}", a.get_info().name, e),
            }
        }
        Err(last)
    }

    fn with(a: &Adapter, t0: Instant) -> Res<Gpu> {
        let info = a.get_info();
        let fl = a.get_texture_format_features(TextureFormat::Rgba16Float).allowed_usages;
        if !fl.contains(TextureUsages::STORAGE_BINDING) {
            return Err("нет записи в текстуры 16 бит".into());
        }
        let (device, queue) = pollster::block_on(a.request_device(&DeviceDescriptor {
            label: Some("uRub"),
            required_limits: a.limits(),
            memory_hints: MemoryHints::MemoryUsage,
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let err: Arc<Mutex<Option<String>>> = Default::default();
        let e2 = err.clone();
        device.on_uncaptured_error(Arc::new(move |e: Error| {
            e2.lock().unwrap_or_else(|p| p.into_inner()).get_or_insert(e.to_string());
        }));
        let e3 = err.clone();
        device.set_device_lost_callback(move |r, m| {
            if !matches!(r, DeviceLostReason::Destroyed) {
                e3.lock().unwrap_or_else(|p| p.into_inner()).get_or_insert(format!("видеокарта отключилась: {m}"));
            }
        });
        let smp = device.create_sampler(&SamplerDescriptor { mag_filter: FilterMode::Linear, min_filter: FilterMode::Linear, ..Default::default() });
        let pipes = SHADERS
            .iter()
            .map(|(n, src)| {
                let m = device.create_shader_module(ShaderModuleDescriptor { label: Some(n), source: ShaderSource::Wgsl((*src).into()) });
                device.create_compute_pipeline(&ComputePipelineDescriptor {
                    label: Some(n),
                    layout: None,
                    module: &m,
                    entry_point: Some("main"),
                    compilation_options: Default::default(),
                    cache: None,
                })
            })
            .collect();
        let g = Gpu {
            device,
            queue,
            smp,
            pipes,
            err,
            name: format!("{} ({:?})", info.name.trim(), info.backend),
            software: info.device_type == DeviceType::Cpu,
            start_ms: t0.elapsed().as_secs_f32() * 1000.0,
        };
        g.check()?;
        Ok(g)
    }

    fn check(&self) -> Res<()> {
        match self.err.lock().unwrap_or_else(|p| p.into_inner()).take() {
            Some(e) => Err(e),
            None => Ok(()),
        }
    }

    fn tex(&self, w: u32, h: u32) -> Tex {
        let t = self.device.create_texture(&TextureDescriptor {
            label: None,
            size: Extent3d { width: w, height: h, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: TextureDimension::D2,
            format: TextureFormat::Rgba16Float,
            usage: TextureUsages::TEXTURE_BINDING | TextureUsages::STORAGE_BINDING,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        Tex { v: t.create_view(&Default::default()), w, h }
    }

    fn buf(&self, size: u64, usage: BufferUsages) -> Buffer {
        self.device.create_buffer(&BufferDescriptor { label: None, size, usage, mapped_at_creation: false })
    }

    /// Дождаться видеокарты и прочитать буфер.
    fn read<R>(&self, b: &Buffer, size: u64, f: impl FnOnce(&[u8]) -> R) -> Res<R> {
        let s = b.slice(..size);
        let ok = Arc::new(Mutex::new(None));
        let o2 = ok.clone();
        s.map_async(MapMode::Read, move |r| *o2.lock().unwrap() = Some(r.is_ok()));
        self.device.poll(PollType::wait_indefinitely()).map_err(|e| e.to_string())?;
        self.check()?;
        if *ok.lock().unwrap() != Some(true) {
            return Err("не удалось прочитать результат с видеокарты".into());
        }
        let r = {
            let v = s.get_mapped_range().map_err(|e| e.to_string())?;
            f(&v)
        };
        b.unmap();
        Ok(r)
    }
}

#[derive(Clone)]
struct Tex {
    v: TextureView,
    w: u32,
    h: u32,
}

/// Кадр, уже лежащий на видеокарте.
struct Loaded {
    key: u64,
    full: Tex,
    half: Tex,
    mot: Vec<Tex>,
    stat: Stat,
    used: u64,
}

/// Очередь проходов: параметры копятся и отправляются одним куском.
struct Rec<'a> {
    g: &'a Gpu,
    ub: &'a Buffer,
    data: Vec<u8>,
    enc: CommandEncoder,
}

impl<'a> Rec<'a> {
    fn new(g: &'a Gpu, ub: &'a Buffer) -> Self {
        Rec { g, ub, data: vec![], enc: g.device.create_command_encoder(&Default::default()) }
    }
    fn run(&mut self, sh: Sh, size: [u32; 2], group: u32, a: [u32; 2], f: &[[f32; 4]], res: &[BindingResource]) {
        let mut p = P { size, a, f: [[0.0; 4]; 8] };
        p.f[..f.len()].copy_from_slice(f);
        let off = self.data.len() as u64;
        debug_assert!(off < USLOT * MAX_PASSES);
        self.data.extend_from_slice(bytemuck::bytes_of(&p));
        self.data.resize(off as usize + USLOT as usize, 0);
        let pipe = &self.g.pipes[sh as usize];
        let mut e = vec![BindGroupEntry {
            binding: 0,
            resource: BindingResource::Buffer(BufferBinding { buffer: self.ub, offset: off, size: std::num::NonZeroU64::new(144) }),
        }];
        e.extend(res.iter().enumerate().map(|(i, r)| BindGroupEntry { binding: i as u32 + 1, resource: r.clone() }));
        let bg = self.g.device.create_bind_group(&BindGroupDescriptor { label: None, layout: &pipe.get_bind_group_layout(0), entries: &e });
        let mut c = self.enc.begin_compute_pass(&Default::default());
        c.set_pipeline(pipe);
        c.set_bind_group(0, &bg, &[]);
        c.dispatch_workgroups(size[0].div_ceil(group), size[1].div_ceil(group), 1);
    }
    fn img(&mut self, sh: Sh, dst: &Tex, a: [u32; 2], f: &[[f32; 4]], res: &[&Tex]) {
        let mut r: Vec<BindingResource> = res.iter().map(|t| BindingResource::TextureView(&t.v)).collect();
        r.push(BindingResource::TextureView(&dst.v));
        if matches!(sh, Sh::Flow | Sh::Weight) {
            r.push(BindingResource::Sampler(&self.g.smp));
        }
        self.run(sh, [dst.w, dst.h], 8, a, f, &r);
    }
    fn send(self) {
        self.g.queue.write_buffer(self.ub, 0, &self.data);
        self.g.queue.submit([self.enc.finish()]);
    }
}

/// Рабочие текстуры и буферы под один размер кадра.
struct Work {
    w: u32,
    h: u32,
    fmt: Fmt,
    ub: Buffer,
    up: Buffer,
    out: Buffer,
    back: Buffer,
    sbuf: Buffer,
    sback: Buffer,
    lev: Vec<Tex>,  // пирамида: полный, 1/2 … 1/32
    band: Vec<Tex>, // полосы и вспомогательные того же размера
    pil: Vec<Tex>,
    reb: Vec<Tex>,
    flow: Vec<Vec<Tex>>, // движение: по уровням, для каждого соседа свой точный уровень
    dif: Tex,
    wt: Vec<Tex>,
    blocks: [u32; 2],
}

const MAXN: usize = 6;

pub struct Engine {
    pub gpu: Gpu,
    work: Option<Work>,
    cache: HashMap<u64, Loaded>,
    tick: u64,
}

fn curve_f(p: &Profile) -> [[f32; 4]; 3] {
    let c = &p.curve;
    [[c[0], c[1], c[2], c[3]], [c[4], c[5], c[6], c[7]], [c[8], 0.0, 0.0, 0.0]]
}

impl Engine {
    pub fn new() -> Res<Engine> {
        Ok(Engine { gpu: Gpu::open()?, work: None, cache: HashMap::new(), tick: 0 })
    }

    fn setup(&mut self, w: u32, h: u32, fmt: Fmt) {
        if let Some(k) = &self.work {
            if k.w == w && k.h == h && k.fmt == fmt {
                return;
            }
        }
        self.work = None;
        let g = &self.gpu;
        let size = w as u64 * h as u64 * fmt.bytes() as u64;
        let half = |n: u32, l: u32| (0..l).fold(n, |a, _| a.div_ceil(2));
        let lt = |l: u32| g.tex(half(w, l), half(h, l));
        let blocks = [w / 32, h / 32];
        let sb = blocks[0] as u64 * blocks[1] as u64 * LEVELS as u64 * 16;
        let su = BufferUsages::STORAGE;
        let nl = Self::mot_levels(w, h);
        self.work = Some(Work {
            w,
            h,
            fmt,
            ub: g.buf(USLOT * MAX_PASSES, BufferUsages::UNIFORM | BufferUsages::COPY_DST),
            up: g.buf(size, su | BufferUsages::COPY_DST),
            out: g.buf(size, su | BufferUsages::COPY_SRC),
            back: g.buf(size, BufferUsages::MAP_READ | BufferUsages::COPY_DST),
            sbuf: g.buf(sb, su | BufferUsages::COPY_SRC),
            sback: g.buf(sb, BufferUsages::MAP_READ | BufferUsages::COPY_DST),
            lev: (0..=LEVELS as u32).map(lt).collect(),
            band: (0..LEVELS as u32).map(lt).collect(),
            pil: (0..LEVELS as u32).map(lt).collect(),
            reb: (0..LEVELS as u32).map(lt).collect(),
            flow: (0..nl).map(|l| vec![lt(l + 1)]).collect(),
            dif: lt(1),
            wt: (0..MAXN).map(|_| lt(1)).collect(),
            blocks,
        });
    }

    /// Уровней поиска движения: самый грубый — примерно 30–60 точек по короткой стороне.
    fn mot_levels(w: u32, h: u32) -> u32 {
        let mut n = 1;
        while w.min(h) >> (n + 1) >= 30 && n < 7 {
            n += 1;
        }
        n
    }

    fn load(&mut self, im: &Image, key: u64) -> Res<bool> {
        self.tick += 1;
        if let Some(l) = self.cache.get_mut(&key) {
            l.used = self.tick;
            return Ok(false);
        }
        let g = &self.gpu;
        let k = self.work.as_ref().unwrap();
        let (w, h) = (im.w, im.h);
        let line = w as usize * im.fmt.bytes();
        if im.row_bytes == line as isize {
            g.queue.write_buffer(&k.up, 0, unsafe { std::slice::from_raw_parts(im.data, line * h as usize) });
        } else {
            let mut v = Vec::with_capacity(line * h as usize);
            for y in 0..h {
                v.extend_from_slice(unsafe { im.row(y) });
            }
            g.queue.write_buffer(&k.up, 0, &v);
        }
        let full = g.tex(w, h);
        let half = g.tex(k.dif.w, k.dif.h);
        let mot: Vec<Tex> = k.flow.iter().map(|f| g.tex(f[0].w, f[0].h)).collect();
        let mut r = Rec::new(g, &k.ub);
        let code = im.fmt as u32;
        r.run(Sh::Upload, [w, h], 8, [code, 0], &[], &[k.up.as_entire_binding(), BindingResource::TextureView(&full.v)]);
        r.img(Sh::Half, &half, [0, 0], &[], &[&full]);
        for l in 0..mot.len() {
            let tmp = &k.flow[l][0];
            r.img(Sh::Mot, tmp, [(l > 0) as u32, 0], &[], &[if l == 0 { &half } else { &mot[l - 1] }]);
            r.img(Sh::Grad, &mot[l], [0, 0], &[], &[tmp]);
        }
        // измерение шума
        let one = [[0.0; 4], [1.0; 4], [1.0; 4], [1.0; 4]];
        let n = k.blocks[0] * k.blocks[1];
        for l in 0..LEVELS {
            let src = if l == 0 { full.clone() } else { k.lev[l].clone() };
            r.img(Sh::Down, &k.lev[l + 1], [0, 0], &[], &[&src]);
            r.img(Sh::Band, &k.band[l], [0, 0], &one, &[&src, &k.lev[l + 1]]);
            r.run(
                Sh::Stat,
                k.blocks,
                4,
                [32 >> l, n * l as u32],
                &[],
                &[BindingResource::TextureView(&k.band[l].v), BindingResource::TextureView(&src.v), k.sbuf.as_entire_binding()],
            );
        }
        let sz = n as u64 * LEVELS as u64 * 16;
        r.enc.copy_buffer_to_buffer(&k.sbuf, 0, &k.sback, 0, sz);
        r.send();
        let stat = g.read(&k.sback, sz, |b| profile::measure(bytemuck::cast_slice(b), n as usize))?;
        self.cache.insert(key, Loaded { key, full, half, mot, stat, used: self.tick });
        Ok(true)
    }

    /// Очистить кадр cur по соседним near (ближние первыми). out — память результата того же размера и формата.
    ///
    /// # Safety
    /// Все указатели должны быть действительны, out — на h строк по out_row байт.
    pub unsafe fn render(&mut self, cur: &Image, near: &[Image], s: &Settings, out: *mut u8, out_row: isize) -> Res<Info> {
        let t0 = Instant::now();
        let (w, h) = (cur.w, cur.h);
        let line = w as usize * cur.fmt.bytes();
        if w < 160 || h < 128 {
            for y in 0..h {
                unsafe { std::ptr::copy_nonoverlapping(cur.row(y).as_ptr(), out.offset(out_row * y as isize), line) };
            }
            return Ok(Info::default());
        }
        self.setup(w, h, cur.fmt);
        let ck = cur.key();
        let mut info = Info::default();
        info.uploaded += self.load(cur, ck)? as usize;
        let mut keys: Vec<u64> = vec![];
        if s.temporal > 0.005 {
            for n in near.iter().take(MAXN) {
                if n.w != w || n.h != h || n.fmt != cur.fmt {
                    continue;
                }
                let k = n.key();
                if k == ck || keys.contains(&k) {
                    continue; // повтор того же кадра: шум в нём тот же самый, усреднять нечего
                }
                info.uploaded += self.load(n, k)? as usize;
                keys.push(k);
            }
        }
        let c = &self.cache[&ck];
        let nb: Vec<&Loaded> = keys.iter().map(|k| &self.cache[k]).collect();
        let mut st: Vec<&Stat> = nb.iter().map(|l| &l.stat).collect();
        st.push(&c.stat);
        let mut p = profile::combine(&st);
        info.level = p.level;
        info.neighbours = nb.len();
        p.y.iter_mut().for_each(|v| *v *= s.strength);
        p.c.iter_mut().for_each(|v| *v *= s.strength);
        let cv = curve_f(&p);

        let g = &self.gpu;
        let k = self.work.as_ref().unwrap();
        let mut r = Rec::new(g, &k.ub);
        // --- время
        let sh = (p.y[1..].iter().map(|v| v * v).sum::<f32>()).sqrt();
        let sc = (p.c[1..].iter().map(|v| v * v).sum::<f32>()).sqrt();
        let (by, bc) = ((sh * 1.1).max(0.35), (sc * 1.1).max(0.35));
        let f0 = [0.5 / (by * by), 0.5 / (bc * bc), 0.25 + 0.95 * s.temporal, (0.25 + s.temporal).min(1.0)];
        let nl = k.flow.len();
        for (i, n) in nb.iter().enumerate() {
            for l in (0..nl).rev() {
                let mode = if l == nl - 1 { 0 } else if l == 0 { 2 } else { 1 };
                let noise = sh * 0.45 * 0.6f32.powi(l as i32);
                // у самого грубого уровня «предыдущего» нет — подставляем любую чужую текстуру
                let prev = if l == nl - 1 { &k.dif } else { &k.flow[l + 1][0] };
                r.img(Sh::Flow, &k.flow[l][0], [mode, 0], &[[noise, 0.0, 0.0, 0.0]], &[&c.mot[l], &n.mot[l], prev]);
            }
            let fl = &k.flow[0][0];
            r.img(Sh::Diff, &k.dif, [0, 0], &[], &[&c.half, &n.half, fl]);
            r.img(Sh::Weight, &k.wt[i], [0, 0], &[f0, cv[0], cv[1], cv[2]], &[&c.half, &k.dif, fl]);
        }
        {
            let v = |t: &'_ Tex| t.v.clone();
            let mut tv = vec![v(&c.full), v(&k.lev[0])];
            for i in 0..MAXN {
                tv.push(v(nb.get(i).map(|n| &n.full).unwrap_or(&c.full)));
            }
            for i in 0..MAXN {
                tv.push(v(&k.wt[i]));
            }
            let rs: Vec<BindingResource> = tv.iter().map(BindingResource::TextureView).collect();
            r.run(Sh::Fuse, [w, h], 8, [nb.len() as u32, 0], &[], &rs);
        }
        // --- пространство
        let sp = s.spatial;
        let kb = if sp > 0.01 { 0.35 + 3.4 * sp * sp + 0.9 * sp } else { 0.0 };
        for l in 0..LEVELS {
            r.img(Sh::Down, &k.lev[l + 1], [0, 0], &[], &[&k.lev[l]]);
            r.img(Sh::Band, &k.band[l], [0, 0], &[[0.0; 4], cv[0], cv[1], cv[2]], &[&k.lev[l], &k.lev[l + 1]]);
        }
        for l in (0..LEVELS).rev() {
            let q = p.c[l] * 1.15 * s.color;
            let f = [
                [p.y[l], q, q, 0.0],
                [kb, kb * 1.6, kb * 1.6, 0.0],
                [s.sharpen * [1.7, 0.9, 0.25, 0.0, 0.0][l], 0.0, 0.0, 0.0],
            ];
            r.img(Sh::Shrink1, &k.pil[l], [0, 0], &f, &[&k.band[l]]);
            let lo = if l == LEVELS - 1 { &k.lev[LEVELS] } else { &k.reb[l + 1] };
            r.img(Sh::Shrink2, &k.reb[l], [0, 0], &f, &[&k.band[l], &k.pil[l], lo]);
        }
        r.run(
            Sh::Compose,
            [w, h],
            8,
            [cur.fmt as u32, s.view as u32],
            &[],
            &[BindingResource::TextureView(&c.full.v), BindingResource::TextureView(&k.reb[0].v), k.out.as_entire_binding()],
        );
        let size = line as u64 * h as u64;
        r.enc.copy_buffer_to_buffer(&k.out, 0, &k.back, 0, size);
        r.send();
        g.read(&k.back, size, |b| {
            for y in 0..h as usize {
                unsafe { std::ptr::copy_nonoverlapping(b[y * line..].as_ptr(), out.offset(out_row * y as isize), line) };
            }
        })?;
        // самые давние кадры выгружаем
        let keep = if w as u64 * h as u64 > 4_000_000 { near.len() + 2 } else { CACHE }; // 4K: бережём память видеокарты
        while self.cache.len() > keep {
            let old = self.cache.values().min_by_key(|l| l.used).map(|l| l.key).unwrap();
            self.cache.remove(&old);
        }
        info.ms = t0.elapsed().as_secs_f32() * 1000.0;
        Ok(info)
    }

    /// Освободить память видеокарты.
    pub fn trim(&mut self) {
        self.cache.clear();
        self.work = None;
        let _ = self.gpu.device.poll(PollType::Poll);
    }
}
