// uRub — ExtendScript (выполняется внутри Premiere Pro)
// В ExtendScript нет JSON — строки собираем вручную. Время везде в тиках (254016000000 в секунде).

var UR_TICKS = 254016000000;

function ur_q(s) {
    s = String(s);
    return '"' + s.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\r/g, "\\r").replace(/\n/g, "\\n").replace(/\t/g, "\\t") + '"';
}
function ur_err(e) { return '{"ok":false,"error":' + ur_q(e && e.toString ? e.toString() : e) + '}'; }
function ur_num(x) { x = Number(x); return isFinite(x) ? String(x) : "0"; }

function ur_frameTicks(seq) {
    try { return String(seq.getSettings().videoFrameRate.ticks); } catch (e) {}
    try { return String(seq.timebase); } catch (e2) {}
    return "10160640000";
}

function ur_interpFps(pi) {
    try {
        var fi = pi.getFootageInterpretation();
        if (fi && fi.frameRate > 0) return fi.frameRate;
    } catch (e) {}
    return 0;
}

// Подходит ли клип: обычный видеофайл (не секвенция, не мультикам, не картинка, не графика)
function ur_notFootage(ti) {
    var pi = ti.projectItem;
    if (!pi) return "нет исходника";
    try { if (pi.isSequence()) return "это вложенная секвенция"; } catch (e) {}
    try { if (pi.isMulticamClip()) return "это мультикам-клип"; } catch (e) {}
    var mp = "";
    try { mp = pi.getMediaPath(); } catch (e) {}
    if (!mp) return "нет файла (графика или титр)";
    if (/\.(png|jpe?g|tiff?|psd|ai|bmp|gif|webp|heic|exr|dpx)$/i.test(mp)) return "это картинка";
    return "";
}

// Выделенные видеоклипы активной секвенции и положение курсора
function ur_selection() {
    try {
        var seq = app.project.activeSequence;
        if (!seq) return '{"ok":true,"seq":null,"clips":[],"skipped":[],"playhead":"0","project":""}';
        var out = [], skipped = [], ph = "0";
        try { ph = String(seq.getPlayerPosition().ticks); } catch (e) {}
        for (var t = 0; t < seq.videoTracks.numTracks; t++) {
            var clips = seq.videoTracks[t].clips;
            for (var c = 0; c < clips.numItems; c++) {
                var ti = clips[c], sel = false;
                try { sel = ti.isSelected(); } catch (e) {}
                if (!sel) continue;
                var why = ur_notFootage(ti);
                if (why) { skipped.push(ur_q(ti.name + " — " + why)); continue; }
                var pi = ti.projectItem, speed = 1, rev = false;
                try { speed = ti.getSpeed(); } catch (e) {}
                try { rev = ti.isSpeedReversed() ? true : false; } catch (e) {}
                out.push('{"track":' + t + ',"name":' + ur_q(ti.name) +
                    ',"media":' + ur_q(pi.getMediaPath()) + ',"nodeId":' + ur_q(pi.nodeId) +
                    ',"start":' + ur_q(ti.start.ticks) + ',"end":' + ur_q(ti.end.ticks) +
                    ',"inT":' + ur_q(ti.inPoint.ticks) + ',"outT":' + ur_q(ti.outPoint.ticks) +
                    ',"speed":' + ur_num(Math.abs(speed)) + ',"reversed":' + (rev || speed < 0 ? "true" : "false") +
                    ',"interpFps":' + ur_num(ur_interpFps(pi)) + '}');
            }
        }
        return '{"ok":true,"seq":{"name":' + ur_q(seq.name) + ',"id":' + ur_q(seq.sequenceID) +
            ',"frameTicks":' + ur_q(ur_frameTicks(seq)) + '},"playhead":' + ur_q(ph) +
            ',"project":' + ur_q(app.project.path || "") + ',"clips":[' + out.join(",") + '],"skipped":[' + skipped.join(",") + ']}';
    } catch (e) { return ur_err(e); }
}

// ---------------------------------------------------------------- укладка результата
function ur_bin(name) {
    var root = app.project.rootItem;
    for (var i = 0; i < root.children.numItems; i++) {
        var it = root.children[i];
        if (it.type === ProjectItemType.BIN && it.name === name) return it;
    }
    return root.createBin(name);
}

function ur_norm(p) { return String(p).replace(/\\/g, "/").toLowerCase(); }

function ur_findItem(bin, path) {
    var want = ur_norm(path);
    for (var i = bin.children.numItems - 1; i >= 0; i--) {
        var it = bin.children[i];
        try { if (it.type === ProjectItemType.CLIP && ur_norm(it.getMediaPath()) === want) return it; } catch (e) {}
    }
    return null;
}

function ur_free(track, a, b) {
    var clips = track.clips;
    for (var c = 0; c < clips.numItems; c++) {
        var s = Number(clips[c].start.ticks), e = Number(clips[c].end.ticks);
        if (s < b && e > a) return false;
    }
    return true;
}

function ur_findClip(seq, trackIdx, startTicks, nodeId) {
    if (trackIdx >= seq.videoTracks.numTracks) return null;
    var clips = seq.videoTracks[trackIdx].clips, best = null, bd = 1e30;
    for (var c = 0; c < clips.numItems; c++) {
        var ti = clips[c], d = Math.abs(Number(ti.start.ticks) - Number(startTicks)), same = true;
        try { if (nodeId) same = ti.projectItem && ti.projectItem.nodeId === nodeId; } catch (e) {}
        if (same && d < bd) { bd = d; best = ti; }
    }
    return bd < UR_TICKS / 120 ? best : null;
}

function ur_comp(ti, match) {
    try {
        for (var i = 0; i < ti.components.numItems; i++)
            if (ti.components[i].matchName === match) return ti.components[i];
    } catch (e) {}
    return null;
}

// Копируем «Движение» и «Непрозрачность». animated — сколько параметров с ключами (их не переносим),
// other — сколько других эффектов осталось на оригинале.
function ur_copyFx(src, dst) {
    var animated = 0, other = 0, names = ["AE.ADBE Motion", "AE.ADBE Opacity"];
    try {
        for (var i = 0; i < src.components.numItems; i++) {
            var mn = src.components[i].matchName;
            if (mn !== names[0] && mn !== names[1]) other++;
        }
    } catch (e) {}
    for (var n = 0; n < names.length; n++) {
        var a = ur_comp(src, names[n]), b = ur_comp(dst, names[n]);
        if (!a || !b) continue;
        for (var p = 0; p < a.properties.numItems && p < b.properties.numItems; p++) {
            var pa = a.properties[p], pb = b.properties[p];
            try {
                if (pa.isTimeVarying()) { animated++; continue; }
                pb.setValue(pa.getValue(), true);
            } catch (e) {}
        }
    }
    return { animated: animated, other: other };
}

function ur_place(seqId, trackIdx, start, dur, nodeId, path, disable, label) {
    try {
        var seq = app.project.activeSequence;
        if (!seq) return '{"ok":false,"error":"Нет активной секвенции"}';
        if (seqId && seq.sequenceID !== seqId) return '{"ok":false,"error":"Открыта другая секвенция. Файл лежит в папке uRub рядом с проектом."}';
        var orig = ur_findClip(seq, trackIdx, start, nodeId);
        if (!orig) return '{"ok":false,"error":"Клип сдвинули или удалили, пока шла обработка. Файл лежит в папке uRub рядом с проектом."}';

        var bin = ur_bin("uRub");
        if (!app.project.importFiles([path], true, bin, false)) return '{"ok":false,"error":"Premiere не смог импортировать файл"}';
        var item = ur_findItem(bin, path);
        if (!item) return '{"ok":false,"error":"Импортированный файл не найден в корзине uRub"}';

        // свободная дорожка над оригиналом
        var a0 = Number(start), b0 = a0 + Number(dur), target = -1;
        for (var t = trackIdx + 1; t < seq.videoTracks.numTracks; t++)
            if (ur_free(seq.videoTracks[t], a0, b0)) { target = t; break; }
        if (target < 0) {
            app.enableQE();
            var n = seq.videoTracks.numTracks;
            qe.project.getActiveSequence().addTracks(1, n, 0);
            seq = app.project.activeSequence;
            if (seq.videoTracks.numTracks <= n) return '{"ok":false,"error":"Не удалось добавить видеодорожку"}';
            target = n;
        }
        var tr = seq.videoTracks[target], tm = new Time();
        tm.ticks = String(start);
        try { tr.overwriteClip(item, tm); } catch (e1) { tr.overwriteClip(item, a0 / UR_TICKS); }

        var placed = ur_findClip(seq, target, start, item.nodeId), fx = { animated: 0, other: 0 };
        if (!placed) return '{"ok":false,"error":"Файл импортирован в корзину uRub, но не лёг на таймлайн. Перетащите его вручную."}';
        try { placed.name = label; } catch (e) {}
        fx = ur_copyFx(orig, placed);
        if (disable) { try { orig.disabled = true; } catch (e) {} }
        return '{"ok":true,"track":' + (target + 1) + ',"animated":' + fx.animated + ',"other":' + fx.other + '}';
    } catch (e) { return ur_err(e); }
}

// ---------------------------------------------------------------- замена исходника во всём проекте
function ur_walk(item, want, found) {
    for (var i = 0; i < item.children.numItems; i++) {
        var it = item.children[i];
        if (it.type === ProjectItemType.BIN) { ur_walk(it, want, found); continue; }
        try { if (it.type === ProjectItemType.CLIP && ur_norm(it.getMediaPath()) === want) found.push(it); } catch (e) {}
    }
}

function ur_relink(from, to) {
    try {
        var found = [], done = 0;
        ur_walk(app.project.rootItem, ur_norm(from), found);
        for (var i = 0; i < found.length; i++) {
            try { if (found[i].canChangeMediaPath && !found[i].canChangeMediaPath()) continue; } catch (e) {}
            found[i].changeMediaPath(to, true);
            try { if (ur_norm(found[i].getMediaPath()) === ur_norm(to)) done++; } catch (e) {}
        }
        if (!done) return '{"ok":false,"error":"Premiere не дал заменить исходник. Файл готов, замените его вручную: правый клик по клипу в проекте → «Заменить медиаданные»."}';
        return '{"ok":true,"count":' + done + '}';
    } catch (e) { return ur_err(e); }
}
