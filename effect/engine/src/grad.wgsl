// яркость + её наклон по x и y: чтобы поиск движения читал всё за одно обращение
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(u.size); let p = vec2<i32>(g.xy);
  let gx = textureLoad(src, clampi(p + vec2<i32>(1, 0), s), 0).x - textureLoad(src, clampi(p - vec2<i32>(1, 0), s), 0).x;
  let gy = textureLoad(src, clampi(p + vec2<i32>(0, 1), s), 0).x - textureLoad(src, clampi(p - vec2<i32>(0, 1), s), 0).x;
  textureStore(dst, p, vec4<f32>(textureLoad(src, p, 0).x, gx * 0.5, gy * 0.5, 0.0));
}
