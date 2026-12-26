// движение от текущего кадра к соседнему на одном уровне пирамиды, от грубого к точному.
// a.x: 0 — самый грубый уровень (перебор), 1 — средний, 2 — самый точный (только уточнение)
// f0.x — уровень шума в этой картинке
@group(0) @binding(0) var<uniform> u: P;
@group(0) @binding(1) var cur: texture_2d<f32>;
@group(0) @binding(2) var nb: texture_2d<f32>;
@group(0) @binding(3) var prev: texture_2d<f32>;
@group(0) @binding(4) var dst: texture_storage_2d<rgba16float, write>;
@group(0) @binding(5) var smp: sampler;

fn near(q: vec2<f32>) -> f32 { return textureSampleLevel(nb, smp, (q + 0.5) / vec2<f32>(u.size), 0.0).x; }

fn sad(p: vec2<i32>, v: vec2<f32>, best: f32) -> f32 {
  var s = 0.0;
  for (var y = -2; y <= 2; y++) {
    for (var x = -2; x <= 2; x++) {
      let q = clampi(p + vec2<i32>(x, y), vec2<i32>(u.size));
      s += abs(textureLoad(cur, q, 0).x - near(vec2<f32>(q) + v));
    }
    if (s > best) { return s; }
  }
  return s;
}

@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) g: vec3<u32>) {
  if (any(g.xy >= u.size)) { return; }
  let p = vec2<i32>(g.xy);
  let pen = 1.5 + u.f[0].x * 1.5;          // шум не должен рвать поле движения
  var v = vec2<f32>(0.0);
  var best = 1e9;
  if (u.a.x == 0u) {
    for (var y = -4; y <= 4; y++) { for (var x = -4; x <= 4; x++) {
      let c = vec2<f32>(f32(x), f32(y));
      let e = sad(p, c, best) + pen * length(c) * 0.6;
      if (e < best) { best = e; v = c; }
    } }
  } else {
    let q = (vec2<f32>(g.xy) + 0.5) * 0.5 - 0.5;
    let base = bilin(prev, q).xy * 2.0;
    v = base; best = sad(p, base, 1e9);
    if (u.a.x == 1u) {
      let ps = vec2<i32>(textureDimensions(prev)); let pc = vec2<i32>(round(q));
      for (var k = 0; k < 9; k++) {
        var c = vec2<f32>(0.0);
        if (k < 8) {
          let sg = select(1, -1, (k & 1) == 0);        // четыре соседа рядом и четыре по диагонали через один
          var o = vec2<i32>(select(0, sg, k < 2), select(sg, 0, k < 2));
          if (k >= 4) { o = vec2<i32>(2 * sg, select(2, -2, k < 6)); }
          c = textureLoad(prev, clampi(pc + o, ps), 0).xy * 2.0;
        }
        let e = sad(p, c, best) + pen * min(length(c - base), 4.0);
        if (e < best) { best = e; v = c; }
      }
    } else if (dot(base, base) > 0.0025) {
      let e = sad(p, vec2<f32>(0.0), best) + pen * 0.5 * min(length(base), 2.0);
      if (e < best) { best = e; v = vec2<f32>(0.0); }
    }
  }
  // уточнение до долей пикселя (Лукас — Канаде), на ровном месте шаг гасится
  let lam = 25.0 * (0.15 + u.f[0].x * u.f[0].x * 1.2);
  let its = select(2, 1, u.a.x == 2u);
  for (var it = 0; it < its; it++) {
    var t = vec3<f32>(lam, lam, 0.0); var b = vec2<f32>(0.0);
    for (var y = -2; y <= 2; y++) { for (var x = -2; x <= 2; x++) {
      let q = clampi(p + vec2<i32>(x, y), vec2<i32>(u.size));
      let c = textureLoad(cur, q, 0).xyz;
      let d = c.x - near(vec2<f32>(q) + v);
      t += vec3<f32>(c.y * c.y, c.z * c.z, c.y * c.z); b += c.yz * d;
    } }
    let st = vec2<f32>(t.y * b.x - t.z * b.y, t.x * b.y - t.z * b.x) / (t.x * t.y - t.z * t.z);
    v += clamp(st, vec2<f32>(-1.0), vec2<f32>(1.0));
  }
  textureStore(dst, g.xy, vec4<f32>(v, best, 0.0));
}
