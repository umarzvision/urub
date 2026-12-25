/* uRub — настройки «Шум», «Сжатие», «Детали». Один и тот же блок в программе и в панели Premiere. */
(function () {
  "use strict";
  var LV = {
    soft: { temporal: 0.6, radius: 2, spatial: 0.35 },
    medium: { temporal: 0.8, radius: 2, spatial: 0.5 },
    strong: { temporal: 1.0, radius: 3, spatial: 0.75 }
  };
  var DEF = { denoise: false, temporal: 0.8, radius: 2, spatial: 0.5, luma: 1, chroma: 1, grain: [1, 1, 1], sharpen: 0,
              dust: false, compress: 0, noise_region: null, profile: null, neural: 0 };
  var IC = {
    noise: '<circle cx="6" cy="6" r="1.4"/><circle cx="12" cy="9" r="1.4"/><circle cx="18" cy="6" r="1.4"/><circle cx="8" cy="15" r="1.4"/><circle cx="16" cy="16" r="1.4"/><circle cx="12" cy="20" r="1"/>',
    comp: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
    det: '<path d="M12 3l2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4z"/>'
  };
  function ic(k) { return '<div class="n"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' + IC[k] + "</svg></div>"; }
  function sw(id) { return '<label class="sw"><input type="checkbox" id="' + id + '"><span></span></label>'; }
  function rng(id, title, max, hint) {
    return '<div class="row"><div class="rl"><label for="' + id + '">' + title + '</label><span class="v" id="v_' + id + '"></span></div>' +
      '<input type="range" id="' + id + '" min="0" max="' + max + '" step="1">' + (hint ? '<p class="hint">' + hint + "</p>" : "") + "</div>";
  }

  function html() {
    return '<div class="card" id="e_cardNoise"><div class="ch">' + ic("noise") + "<h3>Шум</h3>" + sw("e_denoise") + "</div>" +
      '<div class="body"><div class="seg full" id="e_level"><button data-l="soft">Мягко</button><button data-l="medium">Средне</button><button data-l="strong">Сильно</button></div>' +
      '<p class="hint" id="e_noiseInfo"></p>' +
      '<div class="kv"><div class="k" id="e_profText">Профиль: автоматически</div><button class="btn small" id="e_pick" title="Обведите на кадре ровное место: стену, небо, тень. Там не должно быть деталей">Ровный участок</button></div>' +
      '<div class="kv" id="e_profRow"><select id="e_profiles"></select><button class="btn small" id="e_profSave">Сохранить</button><button class="btn small ghost" id="e_profDel" title="Удалить выбранный профиль">✕</button></div>' +
      '<div class="kv" id="e_nameRow" style="display:none"><input type="text" id="e_name" maxlength="60" placeholder="Например: Sony A7 IV, ISO 12800"><button class="btn small" id="e_nameOk">ОК</button></div>' +
      '<details class="more"><summary>Точная настройка</summary>' +
      rng("e_temporal", "По соседним кадрам", 100, "Главный фильтр: сравнивает кадры и убирает то, что меняется случайно. Детали сохраняет лучше всего.") +
      '<div class="row"><div class="rl"><label>Соседних кадров</label></div><div class="seg full" id="e_radius"><button data-r="1">±1</button><button data-r="2">±2</button><button data-r="3">±3</button><button data-r="4">±4</button></div></div>' +
      rng("e_spatial", "Внутри кадра", 100, "Убирает остаток. Если лица становятся гладкими, уменьшите.") +
      rng("e_luma", "Шум яркости", 150) + rng("e_chroma", "Цветной шум", 150) +
      rng("e_g0", "Мелкое зерно", 200) + rng("e_g1", "Среднее зерно", 200) + rng("e_g2", "Крупное зерно и пятна", 200) +
      '<div class="kv"><div class="k">Точки, пыль, битые пиксели</div>' + sw("e_dust") + "</div></details></div></div>" +

      '<div class="card" id="e_cardComp"><div class="ch">' + ic("comp") + "<h3>Сжатие, малый битрейт</h3>" + sw("e_comp") + "</div>" +
      '<div class="body">' + rng("e_compress", "Сила", 100, "Убирает рябь вокруг контуров, квадраты и ступеньки на небе и стенах. Для видео из мессенджеров и соцсетей.") + "</div></div>" +

      '<div class="card" id="e_cardDet"><div class="ch">' + ic("det") + "<h3>Детали</h3></div><div class=\"body\">" +
      rng("e_sharpen", "Резкость", 100, "Усиливает только очищенные детали, шум не поднимает.") +
      '<div class="kv"><div class="k" style="color:inherit"><b>Восстановить нейросетью</b></div>' + sw("e_neuralOn") + "</div>" +
      '<div id="e_neuralBox">' + rng("e_neural", "Доля нейросети", 100) + "</div>" +
      '<p class="hint" id="e_neuralHint"></p></div></div>';
  }

  /* o: { root, settings(), changed(), post(path, data) -> Promise, pick(), toast(text) } */
  function mount(o) {
    o.root.innerHTML = html();
    var $ = function (id) { return document.getElementById(id); };
    var profiles = {}, neural = { available: true, device: null }, last = { compress: 0.6, neural: 0.5 }, auto = null, picking = false;
    var S = o.settings;

    function fill(el) { el.style.setProperty("--p", (el.value - el.min) / (el.max - el.min) * 100 + "%"); }
    function slider(id, get, set) {
      $(id).oninput = function (e) { set(e.target.value / 100); o.changed(); };
      return function () { var v = Math.round(get() * 100); $(id).value = v; $("v_" + id).textContent = v + "%"; fill($(id)); };
    }
    var paints = [
      slider("e_temporal", function () { return S().temporal; }, function (v) { S().temporal = v; }),
      slider("e_spatial", function () { return S().spatial; }, function (v) { S().spatial = v; }),
      slider("e_luma", function () { return S().luma; }, function (v) { S().luma = v; }),
      slider("e_chroma", function () { return S().chroma; }, function (v) { S().chroma = v; }),
      slider("e_sharpen", function () { return S().sharpen; }, function (v) { S().sharpen = v; }),
      slider("e_compress", function () { return S().compress || last.compress; }, function (v) { S().compress = last.compress = Math.max(v, 0.01); }),
      slider("e_neural", function () { return S().neural || last.neural; }, function (v) { S().neural = last.neural = Math.max(v, 0.01); })
    ];
    [0, 1, 2].forEach(function (i) {
      paints.push(slider("e_g" + i, function () { return S().grain[i]; }, function (v) { S().grain = S().grain.slice(); S().grain[i] = v; }));
    });
    function each(sel, f) { Array.prototype.forEach.call(o.root.querySelectorAll(sel), f); }

    each("#e_level button", function (b) { b.onclick = function () { var l = LV[b.dataset.l]; for (var k in l) S()[k] = l[k]; o.changed(); }; });
    each("#e_radius button", function (b) { b.onclick = function () { S().radius = +b.dataset.r; o.changed(); }; });
    $("e_denoise").onchange = function (e) { S().denoise = e.target.checked; o.changed(); };
    $("e_dust").onchange = function (e) { S().dust = e.target.checked; o.changed(); };
    $("e_comp").onchange = function (e) { S().compress = e.target.checked ? last.compress : 0; o.changed(); };
    $("e_neuralOn").onchange = function (e) {
      S().neural = e.target.checked ? last.neural : 0;
      if (e.target.checked && !neural.device) {
        $("e_neuralHint").textContent = "Запускаю нейросеть…";
        o.post("/api/neural", {}).then(function (n) { neural = n; o.changed(); }, function (err) {
          S().neural = 0; neural = { available: false }; o.toast(err.message); o.changed();
        });
      } else o.changed();
    };
    $("e_pick").onclick = function () { picking = !picking; o.pick(picking); paint(); };
    $("e_profiles").onchange = function (e) {
      var v = e.target.value;
      S().noise_region = null; S().profile = v ? profiles[v] : null; S().profileName = v || null; o.changed();
    };
    $("e_profSave").onclick = function () { $("e_nameRow").style.display = ""; $("e_name").focus(); };
    $("e_name").onkeydown = function (e) { e.stopPropagation(); if (e.key === "Enter") $("e_nameOk").click(); };
    $("e_nameOk").onclick = function () {
      var name = $("e_name").value.trim(), p = S().profile || auto;
      $("e_nameRow").style.display = "none"; $("e_name").value = "";
      if (!name) return;
      if (!p) return o.toast("Сначала откройте видео");
      o.post("/api/profiles", { name: name, profile: p }).then(function (a) {
        profiles = a; S().profile = a[name]; S().profileName = name; o.changed(); o.toast("Профиль сохранён: " + name);
      }, function (e) { o.toast(e.message); });
    };
    $("e_profDel").onclick = function () {
      var name = S().profileName;
      if (!name) return;
      o.post("/api/profiles", { name: name }).then(function (a) { profiles = a; S().profile = null; S().profileName = null; o.changed(); });
    };

    function same(l) { var s = S(); return s.temporal === l.temporal && s.radius === l.radius && s.spatial === l.spatial; }
    function paint() {
      var s = S();
      paints.forEach(function (f) { f(); });
      $("e_denoise").checked = s.denoise; $("e_cardNoise").classList.toggle("dim", !s.denoise);
      $("e_dust").checked = s.dust;
      $("e_comp").checked = s.compress > 0; $("e_cardComp").classList.toggle("dim", !(s.compress > 0));
      $("e_neuralOn").checked = s.neural > 0; $("e_neuralOn").disabled = !neural.available;
      $("e_neuralBox").style.display = s.neural > 0 ? "" : "none";
      $("e_neuralHint").textContent = !neural.available ? "Нейросеть на этом компьютере недоступна." :
        "Заново прорисовывает контуры и фактуру в мутном, сжатом видео. Может додумать детали: лица и надписи проверяйте." +
        (neural.device ? (neural.device === "процессор" ? " Подходящей видеокарты нет, считает процессор: очень медленно." : " Считает видеокарта.") : "");
      each("#e_level button", function (b) { b.classList.toggle("on", same(LV[b.dataset.l])); });
      each("#e_radius button", function (b) { b.classList.toggle("on", +b.dataset.r === s.radius); });
      $("e_pick").classList.toggle("primary", picking);
      $("e_pick").textContent = picking ? "Обведите на кадре" : "Ровный участок";
      var sel = $("e_profiles");
      sel.innerHTML = "";
      [""].concat(Object.keys(profiles)).forEach(function (n) {
        var op = document.createElement("option"); op.value = n; op.textContent = n || (s.profile && !s.profileName ? "По выделенному участку" : "Автоматический профиль"); sel.appendChild(op);
      });
      sel.value = s.profileName || "";
      $("e_profDel").style.display = s.profileName ? "" : "none";
      $("e_profText").textContent = "Профиль: " + (s.profileName ? s.profileName : s.profile ? "по участку" : "автоматически");
      var p = s.profile || auto;
      $("e_noiseInfo").textContent = p ? "Уровень шума: " + String(p.level).replace(".", ",") + (p.noise ? " · " + p.noise : "") : "Уровень шума определится, когда откроете видео.";
    }

    return {
      paint: paint,
      setProfiles: function (p) { profiles = p || {}; paint(); },
      setNeural: function (n) { neural = n || neural; if (!neural.available) S().neural = 0; paint(); },
      setAuto: function (r) { auto = r ? Object.assign({ noise: r.noise }, r.profile) : null; paint(); },
      auto: function () { return auto; },
      // участок обведён: снять профиль шума
      region: function (t, reg) {
        picking = false;
        return o.post("/api/profile", { t: t, region: reg }).then(function (p) {
          S().denoise = true; S().noise_region = reg; S().profile = p; S().profileName = null; o.changed();
          o.toast("Профиль снят. Шум: " + p.noise);
        }, function (e) { o.toast(e.message); paint(); });
      },
      stopPick: function () { picking = false; paint(); }
    };
  }
  window.EnhanceUI = { mount: mount, DEF: DEF };
})();
