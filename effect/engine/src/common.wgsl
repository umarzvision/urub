// uRub: общие функции. Значения в текстурах: Y, Cr, Cb в шкале 0..255 (Cr и Cb вокруг нуля), 4-й канал свободный.
struct P {
  size: vec2<u32>,        // размер результата прохода
  a: vec2<u32>,           // дополнительные целые
  f: array<vec4<f32>, 8>, // числа прохода
};

fn clampi(p: vec2<i32>, s: vec2<i32>) -> vec2<i32> { return clamp(p, vec2<i32>(0), s - 1); }

// точное билинейное чтение: встроенная фильтрация видеокарт даёт всего 1/256 пикселя
fn bilin(t: texture_2d<f32>, q: vec2<f32>) -> vec4<f32> {
  let s = vec2<i32>(textureDimensions(t));
  let b = floor(q); let f = q - b; let i = vec2<i32>(b);
  let a0 = textureLoad(t, clampi(i, s), 0);
  let a1 = textureLoad(t, clampi(i + vec2<i32>(1, 0), s), 0);
  let b0 = textureLoad(t, clampi(i + vec2<i32>(0, 1), s), 0);
  let b1 = textureLoad(t, clampi(i + vec2<i32>(1, 1), s), 0);
  return mix(mix(a0, a1, f.x), mix(b0, b1, f.x), f.y);
}

fn cub(x: f32) -> vec4<f32> {   // та же кубика (a = -0.75), что в uRub 2
  let a = -0.75;
  let x1 = x + 1.0; let y = 1.0 - x;
  let w0 = ((a * x1 - 5.0 * a) * x1 + 8.0 * a) * x1 - 4.0 * a;
  let w1 = ((a + 2.0) * x - (a + 3.0)) * x * x + 1.0;
  let w2 = ((a + 2.0) * y - (a + 3.0)) * y * y + 1.0;
  return vec4<f32>(w0, w1, w2, 1.0 - w0 - w1 - w2);
}

fn bicub(t: texture_2d<f32>, q: vec2<f32>) -> vec4<f32> {
  let s = vec2<i32>(textureDimensions(t));
  let b = floor(q); let i = vec2<i32>(b);
  let wx = cub(q.x - b.x); let wy = cub(q.y - b.y);
  var r = vec4<f32>(0.0);
  for (var y = 0; y < 4; y++) {
    var l = vec4<f32>(0.0);
    for (var x = 0; x < 4; x++) { l += wx[x] * textureLoad(t, clampi(i + vec2<i32>(x - 1, y - 1), s), 0); }
    r += wy[y] * l;
  }
  return r;
}

fn to_ycc(c: vec3<f32>) -> vec3<f32> {      // RGB 0..1 -> YCrCb 0..255
  let y = dot(c, vec3<f32>(0.299, 0.587, 0.114));
  return vec3<f32>(y, (c.r - y) * 0.713, (c.b - y) * 0.564) * 255.0;
}
fn to_rgb(v: vec3<f32>) -> vec3<f32> {
  let y = v.x / 255.0; let r = y + v.y / 255.0 / 0.713; let b = y + v.z / 255.0 / 0.564;
  return vec3<f32>(r, (y - 0.299 * r - 0.114 * b) / 0.587, b);
}

// множитель шума по яркости участка: 9 узлов, лежат в двух vec4 и одном числе
fn curve(y: f32, c0: vec4<f32>, c1: vec4<f32>, c2: f32) -> f32 {
  if (y < 16.0) { return mix(c0.x, c0.y, max(y, 0.0) / 16.0); }
  if (y < 32.0) { return mix(c0.y, c0.z, (y - 16.0) / 16.0); }
  if (y < 56.0) { return mix(c0.z, c0.w, (y - 32.0) / 24.0); }
  if (y < 88.0) { return mix(c0.w, c1.x, (y - 56.0) / 32.0); }
  if (y < 128.0) { return mix(c1.x, c1.y, (y - 88.0) / 40.0); }
  if (y < 176.0) { return mix(c1.y, c1.z, (y - 128.0) / 48.0); }
  if (y < 224.0) { return mix(c1.z, c1.w, (y - 176.0) / 48.0); }
  return mix(c1.w, c2, min((y - 224.0) / 31.0, 1.0));
}

// веса 1-4-6-4-1; без массивов: не все драйверы любят массивы внутри функций
fn b5(i: i32) -> f32 { let a = abs(i); return select(select(0.0625, 0.25, a == 1), 0.375, a == 0); }
