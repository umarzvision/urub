// картинка для поиска движения: сглаженная яркость с поднятыми тенями. a.x: 1 — уменьшить вдвое, 2 — ещё и поднять тени
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(textureDimensions(src));
  var v = 0.0;
  if (u.a.x == 0u) {                     // тот же размер, 5×5
    for (var y = -2; y <= 2; y++) { for (var x = -2; x <= 2; x++) {
      v += b5(x) * b5(y) * textureLoad(src, clampi(vec2<i32>(g.xy) + vec2<i32>(x, y), s), 0).x; } }
    v = pow(max(v, 0.0) / 255.0, 0.6) * 255.0;
  } else {                               // вдвое меньше, 4×4 (центр между пикселями)
    for (var y = 0; y < 4; y++) { for (var x = 0; x < 4; x++) {
      v += select(0.125, 0.375, x == 1 || x == 2) * select(0.125, 0.375, y == 1 || y == 2) * textureLoad(src, clampi(vec2<i32>(g.xy) * 2 + vec2<i32>(x - 1, y - 1), s), 0).x; } }
  }
  textureStore(dst, g.xy, vec4<f32>(v, 0.0, 0.0, 0.0));
}
