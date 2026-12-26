// усреднение текущего кадра с соседними. a.x — сколько соседей. Результат: YCrCb, 4-й канал — какая доля шума осталась
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var cur: texture_2d<f32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@group(0) @binding(3) var n0: texture_2d<f32>;
@group(0) @binding(4) var n1: texture_2d<f32>;
@group(0) @binding(5) var n2: texture_2d<f32>;
@group(0) @binding(6) var n3: texture_2d<f32>;
@group(0) @binding(7) var n4: texture_2d<f32>;
@group(0) @binding(8) var n5: texture_2d<f32>;
@group(0) @binding(9) var w0: texture_2d<f32>;
@group(0) @binding(10) var w1: texture_2d<f32>;
@group(0) @binding(11) var w2: texture_2d<f32>;
@group(0) @binding(12) var w3: texture_2d<f32>;
@group(0) @binding(13) var w4: texture_2d<f32>;
@group(0) @binding(14) var w5: texture_2d<f32>;
var<private> acc: vec4<f32>;
var<private> sq: f32;
fn add(n: texture_2d<f32>, wt: texture_2d<f32>, p: vec2<f32>) {
  let f = bilin(wt, (p + 0.5) * 0.5 - 0.5);
  if (f.z < 0.004) { return; }
  let q = p + f.xy * 2.0;
  var c: vec3<f32>;
  if (all(f.xy == vec2<f32>(0.0))) { c = textureLoad(n, vec2<i32>(p), 0).xyz; } else { c = bicub(n, q).xyz; }
  acc += vec4<f32>(c * f.z, f.z); sq += f.z * f.z;
}
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let p = vec2<f32>(g.xy);
  acc = vec4<f32>(textureLoad(cur, g.xy, 0).xyz, 1.0); sq = 1.0;
  if (u.a.x > 0u) { add(n0, w0, p); }
  if (u.a.x > 1u) { add(n1, w1, p); }
  if (u.a.x > 2u) { add(n2, w2, p); }
  if (u.a.x > 3u) { add(n3, w3, p); }
  if (u.a.x > 4u) { add(n4, w4, p); }
  if (u.a.x > 5u) { add(n5, w5, p); }
  textureStore(dst, g.xy, vec4<f32>(acc.xyz / acc.w, sqrt(sq) / acc.w));
}
