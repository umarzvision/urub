// уменьшение вдвое: среднее 2×2
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(textureDimensions(src)); let p = vec2<i32>(g.xy) * 2;
  let v = textureLoad(src, clampi(p, s), 0) + textureLoad(src, clampi(p + vec2<i32>(1, 0), s), 0)
        + textureLoad(src, clampi(p + vec2<i32>(0, 1), s), 0) + textureLoad(src, clampi(p + vec2<i32>(1, 1), s), 0);
  textureStore(dst, g.xy, v * 0.25);
}
