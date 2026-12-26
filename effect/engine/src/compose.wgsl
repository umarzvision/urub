// готовый кадр -> формат Premiere. a.x — формат (как в upload), a.y — вид: 0 результат, 1 что убрано ×5, 2 до/после
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var res: texture_2d<f32>;
@group(0) @binding(3) var<storage, read_write> dst: array<u32>;
fn hash(p: vec2<u32>) -> f32 {
  var h = p.x * 1664525u + p.y * 1013904223u + 374761393u;
  h = (h ^ (h >> 15u)) * 2246822519u; h = (h ^ (h >> 13u)) * 3266489917u;
  return f32(h >> 8u) / 16777216.0;
}
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let a = textureLoad(src, g.xy, 0); let r = textureLoad(res, g.xy, 0);
  var c = to_rgb(r.xyz);
  if (u.a.y == 1u) { c = (to_rgb(a.xyz) - c) * 5.0 + 0.5; }
  if (u.a.y == 2u) {
    let m = i32(u.size.x / 2u); let x = i32(g.x);
    if (x < m) { c = to_rgb(a.xyz); }
    if (abs(x - m) <= i32(u.size.x / 1200u)) { c = vec3<f32>(1.0); }
  }
  let i = g.y * u.size.x + g.x;
  if (u.a.x == 0u) {
    let k = i * 4u;
    dst[k] = bitcast<u32>(c.b); dst[k + 1u] = bitcast<u32>(c.g); dst[k + 2u] = bitcast<u32>(c.r); dst[k + 3u] = bitcast<u32>(a.w);
  } else {
    c = clamp(c + (hash(g.xy) - 0.5) / 255.0, vec3<f32>(0.0), vec3<f32>(1.0));   // лёгкий шум вместо ступенек
    let v = vec4<f32>(c, a.w);
    dst[i] = pack4x8unorm(select(v.wxyz, v.zyxw, u.a.x == 1u));
  }
}
