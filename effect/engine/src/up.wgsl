// общая часть для проходов, которым нужно увеличить нижний уровень пирамиды (как pyrUp)
fn upv(t: texture_2d<f32>, p: vec2<i32>) -> vec4<f32> {
  let s = vec2<i32>(textureDimensions(t)); let b = p / 2; let o = p - b * 2;
  var wx = vec3<f32>(0.125, 0.75, 0.125); var wy = wx;
  if (o.x == 1) { wx = vec3<f32>(0.0, 0.5, 0.5); }
  if (o.y == 1) { wy = vec3<f32>(0.0, 0.5, 0.5); }
  var r = vec4<f32>(0.0);
  for (var y = 0; y < 3; y++) { for (var x = 0; x < 3; x++) {
    let w = wx[x] * wy[y];
    if (w > 0.0) { r += w * textureLoad(t, clampi(b + vec2<i32>(x - 1, y - 1), s), 0); }
  } }
  return r;
}
