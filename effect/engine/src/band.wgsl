// полоса крупности = уровень минус увеличенный нижний. 4-й канал — множитель шума (яркость участка × сколько осталось после времени)
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var hi: texture_2d<f32>;
@group(0) @binding(2) var lo: texture_2d<f32>;
@group(0) @binding(3) var dst: texture_storage_2d<rgba16float, write>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let a = textureLoad(hi, g.xy, 0); let b = upv(lo, vec2<i32>(g.xy));
  textureStore(dst, g.xy, vec4<f32>(a.xyz - b.xyz, b.w * curve(b.x, u.f[1], u.f[2], u.f[3].x)));
}
