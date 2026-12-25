/* uRub — логика панели (без DOM): связь с Premiere и с движком. Работает в CEP (Node) и в Node для тестов. */
(function () {
  "use strict";
  var TICKS = 254016000000;

  function fmtTime(s) {
    if (s == null || !isFinite(s)) return "…";
    s = Math.max(0, Math.round(s));
    var m = Math.floor(s / 60), r = s % 60;
    return m >= 60 ? Math.floor(m / 60) + " ч " + (m % 60) + " мин" : m + ":" + (r < 10 ? "0" : "") + r;
  }

  // Время внутри исходника (секунды файла) для точки таймлайна; вне клипа — его середина
  function mediaTime(clip, playhead, fps) {
    var a = Number(clip.start), b = Number(clip.end), p = Number(playhead);
    if (!(p >= a && p < b)) p = (a + b) / 2;
    var span = Number(clip.outT) - Number(clip.inT), f = (p - a) / Math.max(b - a, 1);
    var t = (Number(clip.inT) + span * (clip.reversed ? 1 - f : f)) / TICKS;
    return clip.interpFps > 0 && fps > 0 ? t * clip.interpFps / fps : t;
  }

  // Примерный размер результата, байт
  function sizeOf(fmt, w, h, fps, sec) {
    var k = w * h / 2073600, mbit = fmt === "mp4" ? Math.max(20, 60 * k) : { prores: 220, prores_lt: 102 }[fmt] * k * fps / 29.97;
    return mbit * 125000 * sec;
  }

  function makeCore(d) {
    // d: { evalES(code) -> Promise<string>, req, extDir, log, onExit? }
    var cp = d.req("child_process"), fs = d.req("fs"), path = d.req("path"), os = d.req("os"), http = d.req("http");
    var cfg = { cmd: null, version: "" };
    try { cfg = JSON.parse(fs.readFileSync(path.join(d.extDir, "config.json"), "utf8")); } catch (e) {}
    var proc = null, base = null, starting = null;

    function es(fn, args) {
      var code = fn + "(" + (args || []).map(function (a) { return JSON.stringify(a); }).join(",") + ")";
      return d.evalES(code).then(function (r) {
        var j;
        try { j = JSON.parse(r); } catch (e) { throw new Error("Ответ Premiere: " + r); }
        if (!j.ok) throw new Error(j.error || "Ошибка Premiere");
        return j;
      });
    }
    function installed() { return !!(cfg.cmd && cfg.cmd[0] && fs.existsSync(cfg.cmd[0])); }

    // Движок: один процесс на всё время работы панели
    function start() {
      if (base) return Promise.resolve(base);
      if (starting) return starting;
      if (!installed()) return Promise.reject(new Error("Программа uRub не найдена. Установите uRub и откройте её один раз."));
      starting = new Promise(function (ok, bad) {
        var p = cp.spawn(cfg.cmd[0], cfg.cmd.slice(1).concat(["--serve"]), { windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
        var out = "", err = "", ready = false;
        var tm = setTimeout(function () { if (!ready) { try { p.kill(); } catch (e) {} bad(new Error("Движок uRub не ответил за 90 секунд")); } }, 90000);
        p.stdin.on("error", function () {});
        p.stdout.on("data", function (b) {
          if (ready) return;
          out += b.toString("utf8");
          var m = /@@URUB (\{.*\})/.exec(out);
          if (m) { ready = true; clearTimeout(tm); proc = p; base = JSON.parse(m[1]).url; ok(base); }
        });
        p.stderr.on("data", function (b) { err = (err + b.toString("utf8")).slice(-4000); });
        p.on("error", function (e) { clearTimeout(tm); bad(new Error("Движок uRub не запустился: " + e.message)); });
        p.on("close", function (c) {
          clearTimeout(tm);
          if (!ready) bad(new Error("Движок uRub закрылся: " + (err.trim().split(/\r?\n/).pop() || "код " + c)));
          if (proc === p) { proc = null; base = null; if (d.onExit) d.onExit(err); }
        });
      });
      starting.then(function () { starting = null; }, function () { starting = null; });
      return starting;
    }
    function call(method, p, data) {
      return start().then(function (url) {
        return new Promise(function (ok, bad) {
          var body = data === undefined ? null : Buffer.from(JSON.stringify(data), "utf8");
          var rq = http.request({ hostname: "127.0.0.1", port: Number(/:(\d+)/.exec(url.slice(6))[1]), path: p, method: method, agent: false,
            headers: body ? { "Content-Type": "application/json", "Content-Length": body.length } : {} }, function (res) {
            var ch = [];
            res.on("data", function (c) { ch.push(c); });
            res.on("end", function () {
              var j;
              try { j = JSON.parse(Buffer.concat(ch).toString("utf8")); } catch (e) { return bad(new Error("Непонятный ответ движка")); }
              res.statusCode === 200 ? ok(j) : bad(new Error(j.error || "HTTP " + res.statusCode));
            });
          });
          rq.on("error", function (e) { bad(new Error("Нет связи с движком uRub: " + e.message)); });
          if (body) rq.write(body);
          rq.end();
        });
      });
    }
    function post(p, x) { return call("POST", p, x || {}); }
    function get(p) { return call("GET", p); }

    // ----------------------------------------------------------- файлы
    function outDir(project, media) {
      var dirs = [];
      if (project) dirs.push(path.join(path.dirname(project), "uRub"));
      dirs.push(path.join(path.dirname(media), "uRub"), path.join(os.homedir(), "Documents", "uRub"));
      for (var i = 0; i < dirs.length; i++) {
        try { fs.mkdirSync(dirs[i], { recursive: true }); fs.accessSync(dirs[i], fs.constants.W_OK); return dirs[i]; } catch (e) {}
      }
      throw new Error("Нет папки, куда можно записать результат");
    }
    function safe(s) {
      return String(s).replace(/\.[a-z0-9]{2,4}$/i, "").replace(/[\\\/:*?"<>|#%&{}$!'@+`=]+/g, "_").replace(/\s+/g, " ").trim().slice(0, 60) || "clip";
    }
    function outName(dir, name, ext) {
      var p = path.join(dir, safe(name) + " - uRub" + ext), n = 2;
      while (fs.existsSync(p) || fs.existsSync(p + ".part" + ext)) p = path.join(dir, safe(name) + " - uRub " + (n++) + ext);
      return p;
    }

    // ----------------------------------------------------------- обработка
    function wait(onProgress) {
      return new Promise(function (ok, bad) {
        (function poll() {
          get("/api/export_status").then(function (s) {
            if (s.state === "running") { onProgress && onProgress(s); return setTimeout(poll, 400); }
            if (s.state === "done") return ok(s);
            bad(new Error(s.state === "cancelled" ? "Отменено" : s.error || "Обработка прервалась"));
          }, bad);
        })();
      });
    }
    function render(clip, seq, project, settings, o, onProgress) {
      var dir = outDir(project, clip.media), out = outName(dir, o.whole ? path.basename(clip.media) : clip.name, o.fmt === "mp4" ? ".mp4" : ".mov");
      var job = { path: clip.media, settings: settings, fmt: o.fmt || "prores", out: out };
      if (!o.whole) job.clip = {
        in_ticks: clip.inT, out_ticks: clip.outT, seq_frame_ticks: seq.frameTicks,
        timeline_ticks: String(Number(clip.end) - Number(clip.start)),
        speed: clip.speed || 1, reversed: !!clip.reversed, interp_fps: clip.interpFps || 0
      };
      return post("/api/export", job).then(function () { return wait(onProgress); });
    }
    function place(clip, seq, r, disable) {
      return es("ur_place", [seq.id, clip.track, String(clip.start), String(r.frames * Number(seq.frameTicks)), clip.nodeId, r.out,
        !!disable, safe(clip.name) + " · uRub"]);
    }

    return {
      cfg: cfg, installed: installed, start: start, post: post, get: get, render: render, place: place,
      selection: function () { return es("ur_selection"); },
      relink: function (a, b) { return es("ur_relink", [a, b]); },
      exists: function (p) { return fs.existsSync(p); },
      stop: function () { var p = proc; proc = null; base = null; if (p) try { p.stdin.end(); } catch (e) {} },
      version: function () { try { return JSON.parse(fs.readFileSync(path.join(d.extDir, "config.json"), "utf8")).version; } catch (e) { return ""; } }
    };
  }

  var api = { makeCore: makeCore, fmtTime: fmtTime, mediaTime: mediaTime, sizeOf: sizeOf, TICKS: TICKS };
  if (typeof window !== "undefined") window.uRubCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
