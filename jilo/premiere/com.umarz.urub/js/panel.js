/* uRub — интерфейс панели Premiere */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  function all(sel, f) { Array.prototype.forEach.call(document.querySelectorAll(sel), f); }
  var R = window.uRubCore, cep = window.__adobe_cep__, core;

  function log(m) { var e = $("log"); e.textContent += new Date().toTimeString().slice(0, 8) + "  " + m + "\n"; e.scrollTop = 1e9; }
  function toast(t) { var e = $("toast"); e.textContent = t; e.classList.remove("hide"); clearTimeout(e._t); e._t = setTimeout(function () { e.classList.add("hide"); }, 3800); }
  function fail(e) { log("✖ " + e.message); toast(e.message); }

  if (cep) {
    var sys = function (t) { var p = decodeURI(cep.getSystemPath(t)); return navigator.platform.indexOf("Win") >= 0 ? p.replace("file:///", "") : p.replace("file://", ""); };
    var ev = function (code) { return new Promise(function (r) { cep.evalScript(code, r); }); };
    var req = window.cep_node ? window.cep_node.require : (typeof require !== "undefined" ? require : null);
    core = R.makeCore({ evalES: ev, req: req, extDir: sys("extension"), log: log, onExit: function (err) { log("Движок закрылся. " + err.trim().split("\n").pop()); loaded = null; } });
    ev("$.evalFile(" + JSON.stringify(sys("extension") + "/jsx/host.jsx") + ")");     // после обновления — без перезапуска Premiere
  } else if (window.uRubTestCore) core = window.uRubTestCore;
  else { document.body.innerHTML = "<p style='padding:20px'>uRub работает внутри Premiere Pro.</p>"; return; }

  // ---------------------------------------------------------------- состояние
  var DEF = Object.assign({ bands: false, direction: "h", strength: 0.85, ceiling: 1.9, smooth: 0.2, flicker: false, flicker_strength: 0.8, color: null, region: null }, EnhanceUI.DEF);
  var set = JSON.parse(JSON.stringify(DEF));
  var opt = { mode: "part", fmt: "prores", disable: true };
  try { Object.assign(opt, JSON.parse(localStorage.getItem("urub_opts") || "{}")); } catch (e) {}
  var links = {};                       // обработанный файл -> оригинал, для «Вернуть оригинал»
  try { links = JSON.parse(localStorage.getItem("urub_links") || "{}"); } catch (e) {}
  function save() { try { localStorage.setItem("urub_opts", JSON.stringify(opt)); localStorage.setItem("urub_links", JSON.stringify(links)); } catch (e) {} }
  var sel = null, sig = "", ph = null, busy = false, stopAll = false, loaded = null, info = null, diag = {};
  var perClip = {};                     // подобранные настройки для каждого клипа
  var ready = false;

  function clip() { return sel && sel.clips[0]; }
  function key(c) { return c.media + "|" + c.inT + "|" + c.outT; }

  // ---------------------------------------------------------------- настройки
  var ui = EnhanceUI.mount({
    root: $("enh"), settings: function () { return set; }, toast: toast,
    changed: function () { paint(); preview(120); }, post: function (p, d) { return core.post(p, d); },
    pick: function (on) { if (on && (!shown || view.mode === "noise")) setView("wipe"); $("box").classList.toggle("pick", on); if (on) { toast("Обведите ровное место без деталей: стену, небо, тень"); $("pv").scrollIntoView({ block: "center" }); } }
  });
  $("bands").onchange = function () { set.bands = this.checked; paint(); preview(50); };
  $("flicker").onchange = function () { set.flicker = this.checked; paint(); preview(50); };
  all("#dir button", function (b) { b.onclick = function () { set.direction = b.dataset.d; paint(); preview(50); }; });
  $("strength").oninput = function () { set.strength = this.value / 100; paint(); preview(150); };
  all("#mode button", function (b) { b.onclick = function () { opt.mode = b.dataset.m; save(); paint(); }; });
  $("fmt").onchange = function () { opt.fmt = this.value; save(); paint(); };
  $("dis").onchange = function () { opt.disable = this.checked; save(); };

  function works() { return set.bands || set.flicker || set.denoise || set.dust || set.compress > 0 || set.sharpen > 0.005 || set.neural > 0; }
  function paint() {
    ui.paint();
    $("bands").checked = set.bands; $("cardLed").classList.toggle("dim", !set.bands); $("flicker").checked = set.flicker;
    all("#dir button", function (b) { b.classList.toggle("on", b.dataset.d === set.direction); });
    $("strength").value = Math.round(set.strength * 100); $("vStrength").textContent = Math.round(set.strength * 100) + "%";
    $("strength").style.setProperty("--p", (set.strength * 100 - 10) / 90 * 100 + "%");
    all("#mode button", function (b) { b.classList.toggle("on", b.dataset.m === opt.mode); });
    $("modeHint").textContent = opt.mode === "part" ? "Чистый кусок ляжет дорожкой выше. Звук и оригинал остаются на месте." :
      "Обработает файл целиком и подставит его вместо исходника во всём проекте. Эффекты, цвет, скорость и нарезка сохранятся, вернуть оригинал можно одной кнопкой.";
    $("disRow").classList.toggle("hide", opt.mode !== "part");
    $("fmt").value = opt.fmt; $("dis").checked = opt.disable;
    var n = sel ? sel.clips.length : 0;
    $("go").disabled = busy || !n || !works() || !core.installed();
    $("go").textContent = n > 1 ? "Очистить клипы: " + n : "Очистить";
    if (clip()) perClip[key(clip())] = set;
    var c = clip(), t = "", cls = "hint";
    if (c && info && loaded === c.media) {
      var whole = opt.mode === "whole", sec = whole ? info.duration : 0;
      if (!whole) sel.clips.forEach(function (x) { sec += (Number(x.end) - Number(x.start)) / R.TICKS; });
      var gb = R.sizeOf(opt.fmt, info.w, info.h, whole ? info.fps : R.TICKS / Number(sel.seq.frameTicks), sec) / 1e9;
      t = "Обработает " + R.fmtTime(sec) + " видео, займёт на диске примерно " + (gb < 1 ? Math.max(1, Math.round(gb * 1000)) + " МБ." : (gb < 10 ? gb.toFixed(1).replace(".", ",") : Math.round(gb)) + " ГБ.");
      if (sec > 300) { cls += " warn"; t += " Это надолго, возможно на часы. Быстрее сначала смонтировать, а потом чистить только нужные куски через «Только этот клип»."; }
    }
    $("sizeHint").className = cls; $("sizeHint").textContent = t;
  }

  // ---------------------------------------------------------------- выделение на таймлайне
  function poll() {
    if (busy || document.hidden) return;
    core.selection().then(function (s) {
      var g = JSON.stringify([s.seq, s.clips, s.skipped]);
      if (g !== sig) { sig = g; sel = s; ph = s.playhead; onSelect(); return; }
      if (s.playhead !== ph) { ph = s.playhead; if (sel) sel.playhead = ph; preview(700); }
    }, function (e) { if ($("seq").textContent !== "нет связи") { $("seq").textContent = "нет связи"; log("Premiere: " + e.message); } });
  }

  function onSelect() {
    var c = clip();
    $("seq").textContent = sel.seq ? sel.seq.name : "нет секвенции";
    $("empty").classList.toggle("hide", !!c); $("clip").classList.toggle("hide", !c); $("pv").classList.toggle("hide", !c);
    $("skipped").classList.toggle("hide", !sel.skipped.length); $("skipped").textContent = sel.skipped.length ? "Пропущу: " + sel.skipped.join("; ") : "";
    if (!c) { paint(); return; }
    $("cname").textContent = sel.clips.length > 1 ? c.name + " и ещё " + (sel.clips.length - 1) : c.name; $("cname").title = c.media;
    $("origRow").classList.toggle("hide", !links[c.media]);
    $("clipNote").textContent = sel.clips.length > 1 ? "Настройки одни на все, шум измерю в каждом" : c.reversed ? "Клип идёт назад: выберите «Весь исходник»" : "";
    set = perClip[key(c)] || JSON.parse(JSON.stringify(DEF));
    ui.setAuto(diag[key(c)] || null); showDiag(diag[key(c)]);
    paint();
    load(c).then(function () {
      if (c !== clip()) return;
      if (!diag[key(c)]) return analyze(false);
      ui.setAuto(diag[key(c)]); preview(0);
    }).catch(function (e) { if (c === clip()) { $("diag").textContent = e.message; log("✖ " + e.message); } });
  }

  function load(c) {
    if (loaded === c.media && info) return Promise.resolve(info);
    $("diag").textContent = ready ? "Открываю файл…" : "Запускаю движок…";
    return core.post("/api/load", { path: c.media }).then(function (i) { loaded = c.media; info = i; ready = true; paint(); return i; });
  }

  function analyze(force) {
    var c = clip();
    if (!c) return;
    $("diag").textContent = "Смотрю, что с картинкой…";
    var a = R.mediaTime(Object.assign({}, c, { reversed: false }), c.start, info.fps), span = (Number(c.outT) - Number(c.inT)) / R.TICKS;
    return load(c).then(function () { return core.post("/api/analyze", { t0: a, t1: a + span }); }).then(function (r) {
      diag[key(c)] = r;
      if (c !== clip()) return;
      var keep = force ? {} : { neural: set.neural };
      set = Object.assign(JSON.parse(JSON.stringify(DEF)), r.settings, keep);
      ui.setAuto(r); showDiag(r); paint(); preview(0);
    }).catch(function (e) { if (c === clip()) $("diag").textContent = e.message; log("✖ " + e.message); });
  }
  $("bAuto").onclick = function () { if (clip()) { delete diag[key(clip())]; analyze(true); } };

  function showDiag(r) {
    if (!r) { $("diag").textContent = ""; return; }
    var t = ["шум " + r.noise];
    t.push(r.compression > 0.6 ? "сильное сжатие" : r.compression > 0.15 ? "есть следы сжатия" : "сжатие в норме");
    if (r.bands) t.push("полосы экрана до ×" + String(r.bands).replace(".", ","));
    $("diag").textContent = "Определил: " + t.join(", ") + ". Настройки подобраны.";
  }

  // ---------------------------------------------------------------- превью
  var view = { mode: "wipe", zoom: "fit", cx: 0.5, cy: 0.5, wipe: 0.5 }, shown = null, pvT = null, pvBusy = false, pvAgain = false;
  function preview(ms) { clearTimeout(pvT); pvT = setTimeout(doPreview, ms || 0); }
  function doPreview() {
    var c = clip();
    if (!c || busy || loaded !== c.media) return;
    if (pvBusy) { pvAgain = true; return; }
    pvBusy = true; pvAgain = false;
    $("busy").classList.remove("hide");
    core.post("/api/preview", { t: R.mediaTime(c, sel.playhead, info.fps), settings: set, width: 1920, noise: view.mode === "noise" }).then(function (r) {
      if (c !== clip()) return;
      shown = r; $("imA").src = r.before; $("imB").src = view.mode === "noise" && r.noise ? r.noise : r.after; layout();
    }).catch(function (e) { fail(e); }).then(function () {
      pvBusy = false; $("busy").classList.add("hide");
      if (pvAgain) preview(0);
    });
  }
  function geom() {
    var b = $("box"), W = b.clientWidth, ar = info ? info.w / info.h : 16 / 9, H = b.clientHeight;
    var fit = Math.min(W / info.w, H / info.h), z = view.zoom === "fit" ? fit : Number(view.zoom) / (window.devicePixelRatio || 1);
    var w = info.w * z, h = info.h * z;
    var x = w <= W ? (W - w) / 2 : Math.min(0, Math.max(W - w, W / 2 - view.cx * w));
    var y = h <= H ? (H - h) / 2 : Math.min(0, Math.max(H - h, H / 2 - view.cy * h));
    return { x: x, y: y, w: w, h: h, W: W, H: H, ar: ar };
  }
  function layout() {
    if (!info) return;
    $("box").style.aspectRatio = info.w >= info.h ? info.w + "/" + info.h : "1/1";
    var g = geom();
    ["imA", "imB"].forEach(function (i) { var s = $(i).style; s.left = g.x + "px"; s.top = g.y + "px"; s.width = g.w + "px"; s.height = g.h + "px"; });
    var wipe = view.mode === "wipe";
    $("clipA").style.clipPath = "inset(0 " + (wipe ? (1 - view.wipe) * 100 : 100) + "% 0 0)";
    $("bar").classList.toggle("hide", !wipe); $("bar").style.left = view.wipe * 100 + "%";
    $("tA").classList.toggle("hide", !wipe); $("tB").textContent = view.mode === "noise" ? "ЧТО УБРАНО" : "ПОСЛЕ";
    all("#view button", function (b) { b.classList.toggle("on", b.dataset.v === view.mode); });
    all("#zoom button", function (b) { b.classList.toggle("on", b.dataset.z === view.zoom); });
    $("imB").style.imageRendering = $("imA").style.imageRendering = view.zoom === "2" ? "pixelated" : "";
  }
  function setView(m) { var was = view.mode; view.mode = m; if (m === "noise" || was === "noise") preview(0); layout(); }
  all("#view button", function (b) { b.onclick = function () { setView(b.dataset.v); }; });
  all("#zoom button", function (b) { b.onclick = function () { view.zoom = b.dataset.z; layout(); }; });
  window.addEventListener("resize", layout);
  (function () {
    var d = null, rect = null;
    $("box").addEventListener("mousedown", function (e) {
      if (!info || !shown) return;
      var r = $("box").getBoundingClientRect(), g = geom();
      d = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy, g: g, r: r, kind: $("box").classList.contains("pick") ? "pick" : e.target === $("bar") ? "bar" : "pan" };
      if (d.kind === "pick") { rect = document.createElement("div"); rect.className = "rect"; $("box").appendChild(rect); }
      e.preventDefault();
    });
    window.addEventListener("mousemove", function (e) {
      if (!d) return;
      if (d.kind === "bar") view.wipe = Math.min(1, Math.max(0, (e.clientX - d.r.left) / d.r.width));
      else if (d.kind === "pan") { view.cx = Math.min(1, Math.max(0, d.cx - (e.clientX - d.x) / d.g.w)); view.cy = Math.min(1, Math.max(0, d.cy - (e.clientY - d.y) / d.g.h)); }
      else {
        rect.style.left = Math.min(d.x, e.clientX) - d.r.left + "px"; rect.style.top = Math.min(d.y, e.clientY) - d.r.top + "px";
        rect.style.width = Math.abs(e.clientX - d.x) + "px"; rect.style.height = Math.abs(e.clientY - d.y) + "px"; return;
      }
      layout();
    });
    window.addEventListener("mouseup", function (e) {
      if (!d) return;
      var k = d; d = null;
      if (k.kind !== "pick") return;
      rect.remove(); $("box").classList.remove("pick");
      var X = function (v) { return Math.min(1, Math.max(0, (v - k.r.left - k.g.x) / k.g.w)); }, Y = function (v) { return Math.min(1, Math.max(0, (v - k.r.top - k.g.y) / k.g.h)); };
      var reg = [X(Math.min(k.x, e.clientX)), Y(Math.min(k.y, e.clientY)), X(Math.max(k.x, e.clientX)), Y(Math.max(k.y, e.clientY))];
      if (Math.abs(e.clientX - k.x) < 5 || Math.abs(e.clientY - k.y) < 5) { ui.stopPick(); return; }
      ui.region(shown.t, reg);
    });
  })();

  // ---------------------------------------------------------------- обработка
  $("go").onclick = function () {
    if (busy || !clip()) return;
    var jobs = sel.clips.slice(), seq = sel.seq, project = sel.project, whole = opt.mode === "whole", o = { fmt: opt.fmt, whole: whole };
    if (whole) { var seen = {}; jobs = jobs.filter(function (c) { return !seen[c.media] && (seen[c.media] = true); }); }
    var many = jobs.length > 1, s = JSON.parse(JSON.stringify(set)), ok = [], bad = [], t0 = Date.now();
    delete s.colorHex;
    busy = true; stopAll = false; paint();
    $("res").classList.add("hide"); $("prog").classList.remove("hide");
    var chain = Promise.resolve();
    jobs.forEach(function (c, i) {
      chain = chain.then(function () {
        if (stopAll) return;
        $("pName").textContent = (many ? i + 1 + " из " + jobs.length + ": " : "") + c.name; progress(null); log("▶ " + c.name);
        return core.render(c, seq, project, s, o, progress).then(function (r) {
          log("✓ " + r.out + " — " + r.frames + " кадров за " + R.fmtTime(r.seconds));
          return (whole ? core.relink(c.media, r.out).then(function (q) { links[r.out] = c.media; save(); return q; }) : core.place(c, seq, r, opt.disable))
            .then(function (q) { ok.push({ clip: c, r: r, q: q }); });
        }).catch(function (e) {
          if (e.message === "Отменено") { stopAll = true; log("Отменено"); return; }
          bad.push(c.name + ": " + e.message); log("✖ " + c.name + ": " + e.message);
        });
      });
    });
    chain.then(function () {
      busy = false; $("prog").classList.add("hide"); result(ok, bad, whole, (Date.now() - t0) / 1000);
      loaded = null; sig = ""; paint(); poll();
    });
  };
  $("cancel").onclick = function () { stopAll = true; $("pTxt").textContent = "Останавливаю…"; core.post("/api/cancel"); };
  function progress(p) {
    var f = p && p.total ? Math.min(1, p.done / p.total) : 0;
    $("pBar").style.width = f * 100 + "%";
    $("pTxt").textContent = p && p.done ? Math.floor(f * 100) + "% · " + String(p.speed).replace(".", ",") + " кадров/с" : "Измеряю шум…";
    $("pEta").textContent = p && p.eta != null && p.done ? "осталось " + R.fmtTime(p.eta) : "";
  }
  function result(ok, bad, whole, secs) {
    var el = $("res"); el.innerHTML = "";
    if (!ok.length && !bad.length) { el.classList.add("hide"); return; }
    function add(cls, t) { var d = document.createElement("div"); d.className = cls; d.textContent = t; el.appendChild(d); }
    if (ok.length) {
      add("cname", "Готово за " + R.fmtTime(secs));
      add("hint", whole ? "Исходник заменён во всём проекте. Чтобы вернуть, выделите клип и нажмите «Вернуть оригинал»." :
        "Результат на дорожке V" + ok[ok.length - 1].q.track + ", над оригиналом. Отменить: Ctrl+Z или ⌘Z.");
      if (!whole && ok.some(function (x) { return x.q.animated || x.q.other; }))
        add("hint warn", "На оригинале есть эффекты или ключи, они сами не переносятся. Выделите оригинал, Ctrl+C, затем на результате «Вставить атрибуты». Или выберите «Весь исходник»: там всё сохранится.");
      var b = document.createElement("button"); b.className = "btn small"; b.style.marginTop = "9px"; b.textContent = "Показать файл";
      b.onclick = function () { core.post("/api/reveal", { path: ok[ok.length - 1].r.out }); }; el.appendChild(b);
    }
    bad.forEach(function (t) { add("hint err", t); });
    el.classList.remove("hide");
  }
  $("bOrig").onclick = function () {
    var c = clip(), orig = links[c.media];
    if (!orig) return;
    if (!core.exists(orig)) return toast("Оригинал не найден: " + orig);
    core.relink(c.media, orig).then(function () { toast("Оригинал возвращён"); sig = ""; poll(); }, fail);
  };

  // ---------------------------------------------------------------- обновления
  $("logBtn").onclick = function () { $("log").classList.toggle("hide"); };
  var ver = core.version(), updT = null;
  $("ver").textContent = ver;
  function showUpd(u) {
    var t = { checking: "· проверяю…", latest: "· последняя версия", downloading: "· скачиваю " + Math.round((u.progress || 0) * 100) + "%", available: "· есть " + u.latest,
      ready: "· " + u.latest + " скачана", manual: "· есть " + u.latest, installing: "· обновляю…", error: "· нет связи с обновлениями" }[u.state] || "";
    $("upd").textContent = t; $("autoUpd").checked = u.auto;
    var go = u.state === "ready" ? "Обновить до " + u.latest : u.state === "available" ? "Скачать " + u.latest : "";
    $("updGo").classList.toggle("hide", !go); $("updGo").textContent = go; $("updGo").dataset.s = u.state;
    if (u.error && u.error !== showUpd.err) log(u.error); showUpd.err = u.error;
    clearTimeout(updT);
    updT = setTimeout(pollUpd, u.state === "downloading" || u.state === "checking" ? 1000 : 60000);
  }
  function pollUpd() { if (ready) core.get("/api/update").then(showUpd, function () {}); else updT = setTimeout(pollUpd, 5000); }
  $("updBtn").onclick = function () { core.post("/api/update_check", {}).then(function (u) { ready = true; showUpd(u); }, fail); };
  $("autoUpd").onchange = function () { core.post("/api/prefs", { auto_update: this.checked }).catch(fail); };
  $("updGo").onclick = function () {
    if ($("updGo").dataset.s === "available") { core.post("/api/update_check", { download: true }).then(showUpd, fail); return; }
    if (busy) return toast("Дождитесь конца обработки");
    core.post("/api/update_install").then(function () {
      busy = true; paint(); $("updGo").disabled = true; $("upd").textContent = "· обновляю…"; log("Ставлю обновление, панель перезагрузится сама");
      var n = 0, tm = setInterval(function () {          // установщик заменит панель — увидим новую версию и перезагрузимся
        var v = core.version();
        if (v && v !== ver) { clearInterval(tm); setTimeout(function () { location.reload(); }, 2500); }
        else if (++n > 150) { clearInterval(tm); busy = false; $("updGo").disabled = false; paint(); fail(new Error("Обновление не установилось. Закройте Premiere и uRub и попробуйте ещё раз.")); }
      }, 2000);
    }, fail);
  };

  // ---------------------------------------------------------------- старт
  paint();
  window.addEventListener("beforeunload", function () { core.stop(); });
  if (!core.installed()) { $("empty").querySelector(".hint").textContent = "Не нахожу программу uRub. Установите её и откройте один раз: панель подключится сама."; }
  else core.start().then(function () { ready = true; return core.get("/api/defaults"); }).then(function (d) {
    ui.setProfiles(d.profiles); ui.setNeural(d.neural); if (sel && clip()) onSelect(); pollUpd();
  }).catch(fail);
  poll(); setInterval(poll, 1000);
})();
