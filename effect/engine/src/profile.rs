//! Профиль шума: по самым ровным участкам нескольких кадров.

pub const LEVELS: usize = 5;
const X: [f32; 9] = [0., 16., 32., 56., 88., 128., 176., 224., 255.];

/// Измерения одного кадра.
#[derive(Clone, Debug, Default)]
pub struct Stat {
    pub y: [f32; 4],
    pub c: [f32; LEVELS],
    pub pts: Vec<(f32, f32)>,
    pub ok: bool,
}

#[derive(Clone, Debug)]
pub struct Profile {
    pub y: [f32; LEVELS],
    pub c: [f32; LEVELS],
    pub curve: [f32; 9],
    pub level: f32,
}

fn pct(v: &mut [f32], p: f32) -> f32 {
    if v.is_empty() {
        return 0.0;
    }
    v.sort_by(|a, b| a.total_cmp(b));
    let k = (v.len() - 1) as f32 * p;
    let i = k as usize;
    let j = (i + 1).min(v.len() - 1);
    v[i] + (v[j] - v[i]) * (k - i as f32)
}

fn median(mut v: Vec<f32>) -> f32 {
    pct(&mut v, 0.5)
}

/// d — по блокам: [y², cr², cb², средняя яркость], подряд для каждого уровня.
pub fn measure(d: &[[f32; 4]], blocks: usize) -> Stat {
    let mut s = Stat::default();
    let mean: Vec<f32> = d[..blocks].iter().map(|b| b[3]).collect();
    let ok: Vec<bool> = mean.iter().map(|&m| m > 6.0 && m < 246.0).collect();
    if ok.iter().filter(|&&b| b).count() < 20 {
        return s;
    }
    for l in 0..LEVELS {
        let b = &d[l * blocks..(l + 1) * blocks];
        if l < 4 {
            let mut v: Vec<f32> = b.iter().zip(&ok).filter(|x| *x.1).map(|x| x.0[0].max(0.0).sqrt()).collect();
            s.y[l] = pct(&mut v, 0.15);
        }
        let mut v: Vec<f32> = b.iter().map(|x| x[1].max(x[2]).max(0.0).sqrt()).collect();
        s.c[l] = pct(&mut v, 0.15);
    }
    for i in 0..8 {
        let mut v = vec![];
        let mut m = 0.0;
        for k in 0..blocks {
            if ok[k] && mean[k] >= X[i] && mean[k] < X[i + 1] {
                v.push(d[k][0].max(0.0).sqrt());
                m += mean[k];
            }
        }
        if v.len() >= 12 {
            let n = v.len() as f32;
            s.pts.push((m / n, pct(&mut v, 0.20)));
        }
    }
    s.ok = true;
    s
}

pub fn combine(st: &[&Stat]) -> Profile {
    let g: Vec<&&Stat> = st.iter().filter(|s| s.ok).collect();
    let mut p = Profile { y: [0.0; LEVELS], c: [0.0; LEVELS], curve: [1.0; 9], level: 0.0 };
    if g.is_empty() {
        return p;
    }
    for l in 0..4 {
        p.y[l] = median(g.iter().map(|s| s.y[l]).collect());
    }
    for l in 0..LEVELS {
        p.c[l] = median(g.iter().map(|s| s.c[l]).collect());
    }
    let pts: Vec<(f32, f32)> = g.iter().flat_map(|s| s.pts.iter().copied()).collect();
    if pts.len() >= 3 && p.y[0] > 0.3 {
        for (i, x) in X.iter().enumerate() {
            let (mut a, mut b) = (0.0f32, 0.0f32);
            for (m, s) in &pts {
                let d = (x - m).abs();
                let w = (-(d / 22.0) * (d / 22.0)).exp() + 1e-4 * (-d / 40.0).exp();
                a += w * s;
                b += w;
            }
            p.curve[i] = (a / b / p.y[0]).clamp(0.4, 3.0);
        }
    }
    let seen = p.curve[1..7].iter().cloned().fold(0.0, f32::max);
    p.level = p.y.iter().map(|v| v * v).sum::<f32>().sqrt() * seen;
    p
}
