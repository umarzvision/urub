// кадр Premiere -> YCrCb. a.x: 0 — BGRA float, 1 — BGRA 8 бит, 2 — ARGB 8 бит
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var<storage, read> src: array<u32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let i = g.y * u.size.x + g.x;
  var c: vec4<f32>;     // RGBA
  if (u.a.x == 0u) {
    let k = i * 4u;
    c = vec4<f32>(bitcast<f32>(src[k + 2u]), bitcast<f32>(src[k + 1u]), bitcast<f32>(src[k]), bitcast<f32>(src[k + 3u]));
  } else {
    let v = unpack4x8unorm(src[i]);
    c = select(v.yzwx, v.zyxw, u.a.x == 1u);
  }
  textureStore(dst, g.xy, vec4<f32>(to_ycc(c.rgb), c.a));
}
