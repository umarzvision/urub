// уточнение по первой оценке (Винер) и сборка вместе с нижними уровнями; f2 — резкость для этой полосы
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var pil: texture_2d<f32>;
@group(0) @binding(3) var lo: texture_2d<f32>;
@group(0) @binding(4) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(u.size); let b = textureLoad(src, g.xy, 0);
  var v = vec3<f32>(0.0);
  for (var y = -1; y <= 1; y++) { for (var x = -1; x <= 1; x++) {
    let q = textureLoad(pil, clampi(vec2<i32>(g.xy) + vec2<i32>(x, y), s), 0).xyz; v += q * q; } }
  v *= 1.2 / 9.0;
  let n = u.f[0].xyz * b.w;
  let n2 = n * n * 0.6 * u.f[1].xyz;
  var r = b.xyz * select(v / (v + n2 + 1e-4), vec3<f32>(1.0), n2 < vec3<f32>(1e-6));
  let t = r.x / 16.0;
  r.x += r.x * u.f[2].x / (1.0 + t * t);
  textureStore(dst, g.xy, vec4<f32>(r + upv(lo, vec2<i32>(g.xy)).xyz, 1.0));
}
