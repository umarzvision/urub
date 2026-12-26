// насколько соседний кадр после совмещения отличается от текущего (в половинном размере)
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var cur: texture_2d<f32>;
@group(0) @binding(2) var nb: texture_2d<f32>;
@group(0) @binding(3) var flow: texture_2d<f32>;
@group(0) @binding(4) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  var v = textureLoad(flow, g.xy, 0).xy;
  v *= clamp((length(v) - 0.05) * 14.0, 0.0, 1.0);     // почти нулевое движение — ровно ноль, статика остаётся резкой
  let q = vec2<f32>(g.xy) + v;
  let d = (textureLoad(cur, g.xy, 0) - bicub(nb, q)).xyz;
  let m = vec2<f32>(u.size) - 0.5;
  let out = select(0.0, 1.0, any(q < vec2<f32>(-0.5)) || any(q > m));
  textureStore(dst, g.xy, vec4<f32>(d, out));
}
