//! uRub — чистка шума на видеокарте. Один код для NVIDIA, AMD, Intel (DirectX 12 / Vulkan) и Mac (Metal).
//!
//! Принцип тот же, что в jilo/enhance.py: профиль шума -> совмещение и усреднение соседних кадров ->
//! подавление остатка отдельно в каждом диапазоне крупности -> резкость по уже чистым деталям.

mod gpu;
pub mod profile;

pub use gpu::{Engine, Gpu};

#[derive(Clone, Copy, PartialEq, Eq, Debug, Hash)]
pub enum Fmt {
    Bgra32f,
    Bgra8,
    Argb8,
}

impl Fmt {
    pub fn bytes(self) -> usize {
        if self == Fmt::Bgra32f { 16 } else { 4 }
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum View {
    Result = 0,
    Noise = 1,
    Split = 2,
}

/// Всё в долях: 1.0 = 100 %.
#[derive(Clone, Copy, Debug)]
pub struct Settings {
    pub strength: f32, // 0..2, 1 — ровно измеренный шум
    pub temporal: f32, // 0..1
    pub spatial: f32,  // 0..1
    pub color: f32,    // 0..2
    pub sharpen: f32,  // 0..1
    pub view: View,
}

impl Default for Settings {
    fn default() -> Self {
        Settings { strength: 1.0, temporal: 0.8, spatial: 0.5, color: 1.0, sharpen: 0.0, view: View::Result }
    }
}

/// Кадр в памяти программы монтажа.
#[derive(Clone, Copy)]
pub struct Image {
    pub data: *const u8,
    pub row_bytes: isize,
    pub w: u32,
    pub h: u32,
    pub fmt: Fmt,
}

impl Image {
    /// # Safety
    /// `data` должен указывать на h строк по row_bytes, в каждой минимум w пикселей.
    pub unsafe fn row(&self, y: u32) -> &[u8] {
        unsafe { std::slice::from_raw_parts(self.data.offset(self.row_bytes * y as isize), self.w as usize * self.fmt.bytes()) }
    }

    /// Отпечаток содержимого: по нему узнаём уже загруженный кадр и повторы.
    pub fn key(&self) -> u64 {
        let mut h: u64 = 0xcbf29ce484222325 ^ ((self.w as u64) << 32 | self.h as u64) ^ ((self.fmt as u64) << 60);
        let step = (self.h / 180).max(1);
        let mut y = 0;
        while y < self.h {
            let r = unsafe { self.row(y) };
            for c in r.chunks_exact(8).step_by(5) {
                h = (h ^ u64::from_le_bytes(c.try_into().unwrap())).wrapping_mul(0x9E3779B97F4A7C15);
                h ^= h >> 29;
            }
            y += step;
        }
        h
    }
}

#[derive(Clone, Debug, Default)]
pub struct Info {
    pub level: f32,       // измеренный шум «на глаз», шкала 0..255
    pub neighbours: usize, // сколько соседних кадров использовано
    pub ms: f32,          // время расчёта
    pub uploaded: usize,  // сколько кадров пришлось загрузить заново
}
