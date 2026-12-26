// вес соседнего кадра. Результат: движение (x, y), вес
// f0: 1/(2·шум²) яркости, цвета, терпимость, доля; f1,f2,f3.x — кривая шума по яркости
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var cur: texture_2d<f32>;
@group(0) @binding(2) var dif: texture_2d<f32>;
@group(0) @binding(3) var flow: texture_2d<f32>;
@group(0) @binding(4) var dst: texture_storage_2d<rgba16float, write>;
@group(0) @binding(5) var smp: sampler;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let p = vec2<i32>(g.xy); let s = vec2<i32>(u.size);
  var e5 = 0.0; var c5 = 0.0; var m9 = 0.0; var o = 0.0; var ym = 0.0;
  for (var y = -2; y <= 2; y++) { for (var x = -2; x <= 2; x++) {
    let q = clampi(p + vec2<i32>(x, y), s);
    let d = textureLoad(dif, q, 0);
    e5 += d.x * d.x; c5 += d.y * d.y + d.z * d.z; o = max(o, d.w);
    ym += textureLoad(cur, q, 0).x;
    // среднее по 10×10: каждое чтение между пикселями берёт сразу четыре
    m9 += textureSampleLevel(dif, smp, (vec2<f32>(p) + vec2<f32>(f32(x), f32(y)) * 2.0 + 1.0) / vec2<f32>(u.size), 0.0).x;
  } }
  let nz = curve(ym / 25.0, u.f[1], u.f[2], u.f[3].x);
  let inv = 1.0 / (nz * nz); m9 /= 25.0;
  let e = (e5 / 25.0 + 6.0 * m9 * m9) * u.f[0].x * inv + 0.5 * c5 / 25.0 * u.f[0].y * inv;
  let w = exp(-max(e - 2.6, 0.0) / (u.f[0].z * 1.6)) * u.f[0].w * (1.0 - o);
  var v = textureLoad(flow, p, 0).xy;
  v *= clamp((length(v) - 0.05) * 14.0, 0.0, 1.0);
  textureStore(dst, p, vec4<f32>(v, w, 0.0));
}
