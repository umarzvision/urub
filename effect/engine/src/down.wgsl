// следующий уровень пирамиды (5×5, шаг 2)
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(textureDimensions(src));
  var v = vec4<f32>(0.0);
  for (var y = -2; y <= 2; y++) { for (var x = -2; x <= 2; x++) {
    v += b5(x) * b5(y) * textureLoad(src, clampi(vec2<i32>(g.xy) * 2 + vec2<i32>(x, y), s), 0); } }
  textureStore(dst, g.xy, v);
}
