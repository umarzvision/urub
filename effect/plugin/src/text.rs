//! Надпись поверх кадра: видеокарта и скорость.
use font8x8::legacy::BASIC_LEGACY;
use urub_engine::Fmt;

pub fn draw(p: *mut u8, row: isize, w: u32, h: u32, fmt: Fmt, lines: &[String]) {
    let k = (h / 360).max(1) as usize * 2;
    let k = if w < 900 { k.max(2) / 2 } else { k };
    let (lh, m) = (10 * k, 6 * k);
    let put = |x: usize, y: usize, v: f32, mix: f32| {
        if x >= w as usize || y >= h as usize {
            return;
        }
        unsafe {
            let q = p.offset(row * y as isize).add(x * fmt.bytes());
            for c in 0..3 {
                match fmt {
                    Fmt::Bgra32f => {
                        let f = (q as *mut f32).add(c);
                        f.write_unaligned(f.read_unaligned() * (1.0 - mix) + v * mix);
                    }
                    _ => {
                        let f = q.add(c + (fmt == Fmt::Argb8) as usize);
                        *f = (*f as f32 * (1.0 - mix) + v * 255.0 * mix) as u8;
                    }
                }
            }
        }
    };
    let cols = lines.iter().map(|l| l.len()).max().unwrap_or(0);
    for y in 0..lines.len() * lh + 2 * k {
        for x in 0..cols * 8 * k + 4 * k {
            put(m + x, m + y, 0.0, 0.65);
        }
    }
    for (i, l) in lines.iter().enumerate() {
        for (j, ch) in l.bytes().enumerate() {
            let g = BASIC_LEGACY[(ch & 127) as usize];
            for (gy, bits) in g.iter().enumerate() {
                for gx in 0..8 {
                    if bits >> gx & 1 == 1 {
                        for a in 0..k {
                            for b in 0..k {
                                put(m + 2 * k + (j * 8 + gx) * k + a, m + 2 * k + i * lh + gy * k + b, 1.0, 1.0);
                            }
                        }
                    }
                }
            }
        }
    }
}
