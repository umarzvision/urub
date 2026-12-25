// Панель Premiere <-> собранный движок и ExtendScript на поддельном Premiere.
// node tests/test_panel.js [путь к urub-cli]    (без пути — запуск из исходников)
const fs = require("fs"), os = require("os"), path = require("path"), vm = require("vm"), cp = require("child_process"), assert = require("assert");
const root = path.dirname(__dirname), src = path.join(root, "jilo/premiere/com.umarz.urub");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "urub ")), cli = process.argv[2] ? [path.resolve(process.argv[2])] : ["python3", path.join(root, "run_jilo.py")];
process.env.URUB_CONFIG = path.join(tmp, "cfg"); process.env.URUB_CEP = path.join(tmp, "cep");
fs.mkdirSync(process.env.URUB_CONFIG);
const full = cli[0] === "python3" ? [cp.execSync("which python3").toString().trim(), cli[1]] : cli;
cp.execFileSync(full[0], full.slice(1).concat("--install-panel"));
const ext = path.join(process.env.URUB_CEP, "com.umarz.urub"), cfg = JSON.parse(fs.readFileSync(path.join(ext, "config.json"), "utf8"));
assert.strictEqual(cfg.version, fs.readFileSync(path.join(root, "VERSION"), "utf8").trim(), "VERSION и jilo/paths.py расходятся");
assert(fs.existsSync(cfg.cmd[0]), "нет движка " + cfg.cmd[0]);
assert(fs.readFileSync(path.join(ext, "CSXS/manifest.xml"), "utf8").includes('BundleVersion="' + cfg.version), "версия в manifest.xml");

// ---- поддельный Premiere
const T = 254016000000, tk = n => ({ ticks: String(n) });
const media = path.join(tmp, "Клип 'ночь' 1.mp4");
const mkItem = (name, p, id) => ({ name, type: 1, nodeId: id, path: p, getMediaPath() { return this.path; }, isSequence: () => false, isMulticamClip: () => false,
  getFootageInterpretation: () => ({ frameRate: 0 }), canChangeMediaPath: () => true, changeMediaPath(q) { this.path = q; return 0; } });
const list = a => new Proxy(a, { get: (t, k) => k === "numItems" || k === "numTracks" ? t.length : t[k] });
const prop = v => ({ v, isTimeVarying: () => false, getValue() { return this.v; }, setValue(x) { this.v = x; } });
const fx = s => list([{ matchName: "AE.ADBE Opacity", properties: list([prop(80)]) }, { matchName: "AE.ADBE Motion", properties: list([prop(s)]) }]);
const mkClip = (it, a, b, i, o, sel, s) => ({ name: it.name, projectItem: it, start: tk(a), end: tk(b), inPoint: tk(i), outPoint: tk(o), isSelected: () => sel, getSpeed: () => 1, isSpeedReversed: () => 0, disabled: false, components: fx(s) });
let id = 1; const src1 = mkItem("ночь.mp4", media, "n" + id++);
const track = c => ({ clips: list(c), overwriteClip(it, t) { c.push(mkClip(it, Number(t.ticks), Number(t.ticks) + T, 0, T, false, 100)); } });
const other = mkClip(src1, 0, T * 30, 0, T * 30, false, 100), v1 = track([mkClip(src1, T * 10, T * 11, T, T * 2, true, 137)]), v2 = track([other]), tracks = [v1, v2];
const seq = { name: "С", sequenceID: "s1", videoTracks: list(tracks), getSettings: () => ({ videoFrameRate: tk(T / 25) }), getPlayerPosition: () => tk(T * 10.5) };
const bin = n => ({ name: n, type: 2, children: list([]) }), rootBin = bin("root"); rootBin.children.push(src1);
rootBin.createBin = n => { const b = bin(n); rootBin.children.push(b); return b; };
const ctx = vm.createContext({ ProjectItemType: { CLIP: 1, BIN: 2 }, Time: function () {}, app: { enableQE() {}, project: { activeSequence: seq, path: path.join(tmp, "Проект.prproj"), rootItem: rootBin,
  importFiles(f, s, b) { b.children.push(mkItem(path.basename(f[0]), f[0], "n" + id++)); return true; } } }, qe: { project: { getActiveSequence: () => ({ addTracks() { tracks.push(track([])); } }) } } });
vm.runInContext(fs.readFileSync(path.join(src, "jsx/host.jsx"), "utf8"), ctx);

(async () => {
  // как в Premiere: код панели живёт в окне браузера, где URL и прочее не из Node
  class BrowserURL { constructor(p, b) { this.href = b.replace(/\/$/, "") + p; } }
  const win = vm.createContext({ window: {}, URL: BrowserURL, Buffer, setTimeout, clearTimeout, console });
  vm.runInContext(fs.readFileSync(path.join(ext, "js/core.js"), "utf8"), win);
  const core = win.window.uRubCore.makeCore({ req: require, extDir: ext, log: console.log, evalES: async c => vm.runInContext(c, ctx) });
  await core.start();
  const ff = cp.execFileSync(full[0], full.slice(1).concat("--check")); console.log(ff.toString().trim());
  // ролик делаем самим движком: ffmpeg лежит внутри программы
  const d = await core.get("/api/defaults"); assert(d.neural.available, "нет нейросети");
  fs.copyFileSync(path.join(__dirname, "clip.mp4"), media);
  const s = await core.selection(); assert.strictEqual(s.clips.length, 1); assert.strictEqual(s.clips[0].media, media);
  const info = await core.post("/api/load", { path: media }); assert.strictEqual(info.w, 640);
  const a = await core.post("/api/analyze", { t0: 1, t1: 2 }); console.log("автоподбор:", a.noise, a.compression);
  const pv = await core.post("/api/preview", { t: 1.5, settings: a.settings, noise: true }); assert(pv.after.length > 5000 && pv.noise);
  const set = Object.assign({}, a.settings, { denoise: true });
  let n = 0; const r = await core.render(s.clips[0], s.seq, s.project, set, { fmt: "prores" }, () => n++);
  assert.strictEqual(r.frames, 25); assert(r.out.startsWith(path.join(tmp, "uRub")), r.out);
  const p = await core.place(s.clips[0], s.seq, r, true);
  assert.strictEqual(p.track, 3, "V2 занята — нужна новая дорожка"); assert(v1.clips[0].disabled);
  assert.strictEqual(tracks[2].clips[0].components[1].properties[0].v, 137, "масштаб перенесён");
  // весь исходник: замена и возврат
  const w = await core.render(s.clips[0], s.seq, s.project, set, { fmt: "prores_lt", whole: true });
  assert.strictEqual(w.frames, info.frames);
  await core.relink(media, w.out); assert.strictEqual(src1.path, w.out);
  await core.relink(w.out, media); assert.strictEqual(src1.path, media);
  await assert.rejects(core.relink("/нет/такого", media).catch(e => { throw new Error(e.message); }));
  // отмена
  const c = core.render(s.clips[0], s.seq, s.project, set, { fmt: "prores", whole: true }); setTimeout(() => core.post("/api/cancel"), 700);
  await assert.rejects(c.catch(e => { throw new Error(e.message); }), /Отменено/);
  core.stop(); console.log("Панель: все проверки пройдены"); setTimeout(() => process.exit(0), 500);
})().catch(e => { console.error(e); process.exit(1); });
