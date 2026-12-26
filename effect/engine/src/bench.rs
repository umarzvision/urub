//! Проверка на сырых кадрах: urub-bench вход.raw выход.raw W H [ключ=значение …]
//! fmt=0|1|2 r=2 strength=1 temporal=0.8 spatial=0.5 color=1 sharpen=0 view=0
use urub_engine::*;

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (w, h): (u32, u32) = (a[3].parse().unwrap(), a[4].parse().unwrap());
    let get = |k: &str, d: f32| a[5..].iter().find_map(|s| s.strip_prefix(&format!("{k}="))).map(|v| v.parse().unwrap()).unwrap_or(d);
    let fmt = [Fmt::Bgra32f, Fmt::Bgra8, Fmt::Argb8][get("fmt", 1.0) as usize];
    let s = Settings {
        strength: get("strength", 1.0),
        temporal: get("temporal", 0.8),
        spatial: get("spatial", 0.5),
        color: get("color", 1.0),
        sharpen: get("sharpen", 0.0),
        view: [View::Result, View::Noise, View::Split][get("view", 0.0) as usize],
    };
    let data = std::fs::read(&a[1]).unwrap();
    let line = w as usize * fmt.bytes();
    let fs = line * h as usize;
    let n = data.len() / fs;
    let im = |i: usize| Image { data: data[i * fs..].as_ptr(), row_bytes: line as isize, w, h, fmt };
    let mut e = Engine::new().expect("видеокарта");
    eprintln!("{} | запуск {:.0} мс", e.gpu.name, e.gpu.start_ms);
    let r = get("r", 2.0) as i64;
    let mut out = vec![0u8; data.len()];
    let mut ms = vec![];
    for i in 0..n {
        let near: Vec<Image> =
            (1..=r).flat_map(|k| [i as i64 - k, i as i64 + k]).filter(|&j| j >= 0 && j < n as i64).map(|j| im(j as usize)).collect();
        let q = unsafe { e.render(&im(i), &near, &s, out[i * fs..].as_mut_ptr(), line as isize) }.expect("расчёт");
        if i == 0 || i == n / 2 {
            eprintln!("кадр {i}: шум {:.2}, соседей {}, загружено {}, {:.0} мс", q.level, q.neighbours, q.uploaded, q.ms);
        }
        ms.push(q.ms);
    }
    ms.sort_by(|a, b| a.total_cmp(b));
    eprintln!("обычно {:.1} мс на кадр = {:.1} кадров/с", ms[n / 2], 1000.0 / ms[n / 2]);
    std::fs::write(&a[2], out).unwrap();
}
