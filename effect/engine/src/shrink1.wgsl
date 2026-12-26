// подавление шума в полосе, первая грубая оценка. f0 — шум Y,Cr,Cb; f1 — сила по каналам
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(u.size); let b = textureLoad(src, g.xy, 0);
  var v = vec3<f32>(0.0);
  for (var y = -2; y <= 2; y++) { for (var x = -2; x <= 2; x++) {
    let q = textureLoad(src, clampi(vec2<i32>(g.xy) + vec2<i32>(x, y), s), 0).xyz; v += q * q; } }
  let n = u.f[0].xyz * b.w;
  let k = max(vec3<f32>(1.0) - n * n * 1.15 * u.f[1].xyz / (v / 25.0 + 1e-4), vec3<f32>(0.0));
  textureStore(dst, g.xy, vec4<f32>(b.xyz * k, b.w));
}
