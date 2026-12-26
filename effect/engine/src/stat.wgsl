// средний квадрат полосы по блокам 32×32 исходного кадра. a.x — сторона блока на этом уровне, a.y — сдвиг в буфере
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var band: texture_2d<f32>;
@group(0) @binding(2) var lev: texture_2d<f32>;
@group(0) @binding(3) var<storage, read_write> dst: array<vec4<f32>>;
@compute @workgroup_size(4, 4)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let s = vec2<i32>(textureDimensions(band)); let n = i32(u.a.x);
  var v = vec4<f32>(0.0);
  for (var y = 0; y < n; y++) { for (var x = 0; x < n; x++) {
    let p = clampi(vec2<i32>(g.xy) * n + vec2<i32>(x, y), s);
    let b = textureLoad(band, p, 0).xyz;
    v += vec4<f32>(b * b, textureLoad(lev, p, 0).x);
  } }
  dst[u.a.y + g.y * u.size.x + g.x] = v / f32(n * n);
}
