// Скриншоты программы и панели в настоящем браузере с настоящим движком.
// node tests/ui_shots.js <видео> <папка>
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path"), fs = require("fs"), http = require("http"), cp = require("child_process");
const root = path.dirname(__dirname), video = path.resolve(process.argv[2]), out = path.resolve(process.argv[3]);
(async () => {
  const cep = fs.mkdtempSync("/tmp/cep"), env = Object.assign({}, process.env, { URUB_CEP: cep, URUB_CONFIG: fs.mkdtempSync("/tmp/cfg") });
  cp.execFileSync("python3", [path.join(root, "run_jilo.py"), "--install-panel"], { env });
  const ext = path.join(cep, "com.umarz.urub");
  Object.assign(process.env, env);
  const C = require(path.join(ext, "js/core.js"));
  const T = C.TICKS, sel = { ok: true, seq: { name: "Репортаж", id: "s1", frameTicks: String(T / 25) }, playhead: String(T * 10.4), project: "", skipped: [],
    clips: [{ track: 0, name: "интервью ночь.mp4", media: video, nodeId: "n1", start: String(T * 10), end: String(T * 11), inT: "0", outT: String(T), speed: 1, reversed: false, interpFps: 0 }] };
  const calls = [];
  const core = C.makeCore({ req: require, extDir: ext, log: console.log, evalES: async code => { if (/^ur_selection/.test(code)) return JSON.stringify(sel); calls.push(code); return '{"ok":true,"track":2,"animated":0,"other":0,"count":1}'; } });
  const url = await core.start();
  const b = await chromium.launch(), errs = [];
  const watch = p => { p.on("pageerror", e => errs.push(String(e))); p.on("console", m => m.type() === "error" && errs.push(m.text())); };
  // --- программа
  let p = await b.newPage({ viewport: { width: 1400, height: 860 } }); watch(p);
  await p.goto(url);
  await p.screenshot({ path: out + "/app0.png" });
  await p.evaluate(v => Jilo.loadPath(v), video);
  await p.waitForFunction(() => document.querySelector("#statusText").textContent && !document.querySelector("#busy").classList.contains("on"), null, { timeout: 90000 });
  await p.screenshot({ path: out + "/app1.png" });
  await p.click('#zoomSeg [data-z="4"]'); await p.waitForTimeout(9000); await p.screenshot({ path: out + "/app2.png" });
  await p.click('#zoomSeg [data-z="1"]'); await p.click("#e_pick");
  const r = await p.locator("#cvA").boundingBox();
  await p.mouse.move(r.x + r.width * .4, r.y + r.height * .3); await p.mouse.down(); await p.mouse.move(r.x + r.width * .47, r.y + r.height * .42, { steps: 4 }); await p.mouse.up();
  await p.waitForTimeout(5000); await p.click("#btnMenu"); await p.waitForTimeout(400); await p.screenshot({ path: out + "/app3.png" });
  console.log("профиль:", await p.textContent("#e_noiseInfo"), "|", await p.textContent("#e_profText"));
  // --- панель
  p = await b.newPage({ viewport: { width: 380, height: 1500 } }); watch(p);
  await p.exposeFunction("tc", async (m, a) => { try { return { v: await (m === "wait" ? null : core[m](...a)) }; } catch (e) { return { e: e.message }; } });
  await p.exposeFunction("tren", async a => { try { return { v: await core.render(...a, null) }; } catch (e) { return { e: e.message }; } });
  await p.addInitScript(() => {
    const w = f => async (...a) => { const r = await f(a); if (r.e) throw new Error(r.e); return r.v; };
    window.uRubTestCore = { cfg: {}, installed: () => true, version: () => "2.0.1", exists: () => true, stop() {}, render: (c, s, pr, st, o) => w(x => tren(x))(c, s, pr, st, o) };
    ["start", "post", "get", "place", "selection", "relink"].forEach(m => window.uRubTestCore[m] = (...a) => w(x => tc(m, x))(...a));
  });
  await p.goto("file://" + ext + "/index.html");
  await p.waitForFunction(() => document.querySelector("#imB").src && document.querySelector("#busy").classList.contains("hide"), null, { timeout: 90000 });
  await p.waitForTimeout(500); await p.screenshot({ path: out + "/panel1.png", fullPage: true });
  await p.click('#view [data-v="noise"]'); await p.click('#zoom [data-z="1"]'); await p.waitForTimeout(8000); await p.locator("#pv").screenshot({ path: out + "/panel2.png" });
  await p.click("#go"); await p.waitForFunction(() => !document.querySelector("#res").classList.contains("hide"), null, { timeout: 200000 });
  await p.screenshot({ path: out + "/panel3.png", fullPage: true });
  console.log("Premiere:", calls); console.log("ошибки в консоли:", errs);
  // чужая страница не должна достучаться до движка
  const bad = await new Promise(ok => http.get(url + "api/defaults", { headers: { Origin: "https://evil.example" } }, r => ok(r.statusCode))); console.log("чужой сайт:", bad);
  await b.close(); core.stop(); process.exit(errs.length || bad !== 403 ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
