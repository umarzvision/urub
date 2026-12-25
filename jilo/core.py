# -*- coding: utf-8 -*-
"""
uRub (бывший Jilo) — движок.
Студия видеопродакшена «Азия-Плюс».

Что умеет:
  • полосы LED-экрана (горизонтальные или вертикальные) — построчная коррекция
    только на пикселях экрана, спикер и всё остальное не трогается;
  • мерцание всего кадра (свет «пульсирует») — выравнивание общей яркости;
  • сглаживание экрана — убирает шум и пиксельную сетку там, где фильтр
    осветлял полосы;
  • цвет экрана: синий по умолчанию или любой, взятый пипеткой;
  • область: можно ограничить работу прямоугольником;
  • улучшение картинки (enhance.py): шум от нехватки света, следы сжатия, резкость.
"""
import math
import os
import re
import shutil
import sys
import time
import subprocess
from collections import deque
from fractions import Fraction

import numpy as np
import cv2

from . import enhance

# ---------------------------------------------------------------- константы
VAL_MIN, VAL_MAX = 30, 250
REL_MIN = 0.22
WIN = 8
PCT = 85
DEADZONE = 0.01
ROW_MIN_FRAC = 0.06
GATE_LO, GATE_HI = 0.10, 0.20
MOTION_LO, MOTION_HI = 4, 10
STRIPS = 4
HOLE_MAX = 0.06

DEFAULTS = {
    "bands": True,          # убирать полосы экрана
    "direction": "h",       # "h" — горизонтальные, "v" — вертикальные
    "strength": 0.85,       # 0.1..1.0
    "ceiling": 1.9,         # 1.3..2.4
    "smooth": 0.2,          # 0..1 — сглаживание шума и сетки экрана
    "flicker": False,       # мерцание всего кадра
    "flicker_strength": 0.8,
    "color": None,          # None — синий экран; [h, s, v] — цвет с пипетки (OpenCV HSV)
    "region": None,         # None — весь кадр; [x0, y0, x1, y1] в долях 0..1
}
DEFAULTS.update(enhance.DEFAULTS)
DEFAULTS["sharpen"] = 0.0

PRESETS = {
    "soft":   {"strength": 0.7,  "ceiling": 1.6,  "smooth": 0.25},
    "medium": {"strength": 0.85, "ceiling": 1.9,  "smooth": 0.2},
    "strong": {"strength": 1.0,  "ceiling": 2.4,  "smooth": 0.35},
}


def settings_from(d=None):
    s = dict(DEFAULTS)
    for k, v in (d or {}).items():
        if k in s:
            s[k] = v
    enhance.clean_settings(s)
    s["sharpen_on"] = s["sharpen"] > 0.005
    s["strength"] = float(min(max(float(s["strength"]), 0.0), 1.0))
    s["ceiling"] = float(min(max(float(s["ceiling"]), 1.05), 3.0))
    s["smooth"] = float(min(max(float(s["smooth"]), 0.0), 1.0))
    s["flicker_strength"] = float(min(max(float(s["flicker_strength"]), 0.0), 1.0))
    s["bands"] = bool(s["bands"])
    s["flicker"] = bool(s["flicker"])
    s["direction"] = "v" if s["direction"] == "v" else "h"
    r = s["region"]
    if r:
        x0, y0, x1, y1 = [float(min(max(t, 0.0), 1.0)) for t in r]
        x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
        s["region"] = [x0, y0, x1, y1] if (x1 - x0) > 0.02 and (y1 - y0) > 0.02 else None
    c = s["color"]
    s["color"] = [int(c[0]), int(c[1]), int(c[2])] if c else None
    return s


def get_ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0   # не открывать консоль на Windows


def _popen(cmd, **kw):
    if NO_WINDOW:
        kw["creationflags"] = NO_WINDOW
    return subprocess.Popen(cmd, **kw)


def _run(cmd, **kw):
    if NO_WINDOW:
        kw["creationflags"] = NO_WINDOW
    return subprocess.run(cmd, **kw)


# ---------------------------------------------------------------- helpers
def smoothstep(x, a, b):
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def h_shift(a, b, maxs=40):
    n = len(a)
    full = np.correlate(a, b, mode="full")[n - 1 - maxs: n + maxs]
    cnt = n - np.abs(np.arange(-maxs, maxs + 1))
    return int(np.argmax(full / cnt)) - maxs


def _row_median(vh, m, min_cnt):
    x = np.where(m, vh, 255).astype(np.uint8)
    x.sort(axis=1)
    cnt = m.sum(axis=1)
    ok = cnt >= min_cnt
    p = np.full(len(cnt), np.nan, np.float32)
    rows = np.nonzero(ok)[0]
    p[rows] = x[rows, cnt[rows] // 2]
    return p, ok


def _fill(p, ok, fallback=None):
    rows = np.nonzero(ok)[0]
    if len(rows) < 20:
        return fallback
    idx = np.arange(len(p))
    q = np.interp(idx, rows, p[rows]).astype(np.float32)
    return cv2.medianBlur(q.reshape(-1, 1), 5).ravel()


def _level(p):
    return max(float(np.percentile(p, 90)), 1.0)


def fill_holes(m):
    inv = (~m).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    if n <= 1:
        return m
    h, w = m.shape
    x, y, bw, bh, area = stats[:, 0], stats[:, 1], stats[:, 2], stats[:, 3], stats[:, 4]
    touches = (x == 0) | (y == 0) | (x + bw >= w) | (y + bh >= h)
    hole = (~touches) & (area <= HOLE_MAX * h * w)
    hole[0] = False
    return m | hole[lab]


def sample_color(img_bgr, x, y, r=6):
    """Цвет экрана в точке (x, y — доли 0..1): медиана HSV в квадрате вокруг."""
    H, W = img_bgr.shape[:2]
    cx, cy = int(x * (W - 1)), int(y * (H - 1))
    r = max(2, int(r * W / 1920))
    patch = img_bgr[max(0, cy - r):cy + r + 1, max(0, cx - r):cx + r + 1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    h = int(np.median(hsv[:, 0])); s = int(np.median(hsv[:, 1])); v = int(np.median(hsv[:, 2]))
    b, g, rr = [int(t) for t in np.median(patch.reshape(-1, 3), axis=0)]
    return {"hsv": [h, s, v], "hex": "#%02x%02x%02x" % (rr, g, b)}


# ---------------------------------------------------------------- процессор
class _Frame:
    __slots__ = ("idx", "img", "work", "hs", "vh", "vq", "prof", "frac", "cp", "dx", "lum", "shot")


class Processor:
    """Подаём кадры по одному (push), получаем обработанные с задержкой WIN кадров.

    Каждый результат — кортеж (index, исходный_кадр, обработанный_кадр, stats).
    """

    def __init__(self, settings=None):
        self.s = settings_from(settings)
        self.buf = deque()
        self.center = 0
        self.n_in = 0
        self._region_cache = {}
        self._shot = 0
        self._prev_vq = None

    # ---------- цветовая маска экрана
    def _color_mask(self, hsv):
        h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        vr = (v >= VAL_MIN) & (v <= VAL_MAX)
        c = self.s["color"]
        if c is None:
            return (h >= 95) & (h <= 135) & (s >= 50) & vr
        h0, s0, v0 = c
        if s0 >= 45:   # цветной экран
            dh = np.abs(h.astype(np.int16) - h0)
            dh = np.minimum(dh, 180 - dh)
            return (dh <= 18) & (s >= max(35, int(0.45 * s0))) & vr
        # белый/серый экран
        return (s <= max(40, s0 + 35)) & vr

    def _tmed_min(self):
        c = self.s["color"]
        return 60.0 if c is None else float(min(60.0, 0.45 * c[2]))

    def _region(self, shape):
        r = self.s["region"]
        if not r:
            return None
        if self.s["direction"] == "v":
            r = [r[1], r[0], r[3], r[2]]
        key = (shape, tuple(r))
        if key not in self._region_cache:
            h, w = shape
            m = np.zeros(shape, bool)
            m[int(r[1] * h):int(np.ceil(r[3] * h)), int(r[0] * w):int(np.ceil(r[2] * w))] = True
            self._region_cache[key] = m
        return self._region_cache[key]

    # ---------- подготовка кадра
    def _prepare(self, img):
        fr = _Frame()
        fr.idx = self.n_in
        fr.img = img
        work = cv2.transpose(img) if self.s["direction"] == "v" else img
        fr.work = work
        if work.dtype != np.uint8:                 # анализ — по 8 битам, сама правка — в полной точности
            work = cv2.convertScaleAbs(work, alpha=1 / 257.0)
        small = cv2.resize(work, (work.shape[1] // 2, work.shape[0] // 2), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        hs = self._color_mask(hsv)
        reg = self._region(hs.shape)
        if reg is not None:
            hs &= reg
        fr.hs = hs
        fr.vh = hsv[..., 2]
        fr.vq = cv2.resize(fr.vh, (fr.vh.shape[1] // 2, fr.vh.shape[0] // 2), interpolation=cv2.INTER_AREA)
        fr.prof = None
        fr.frac = 0.0
        c = fr.vq.astype(np.float32).mean(axis=0)
        c = c - cv2.GaussianBlur(c.reshape(1, -1), (0, 0), 15).ravel()
        fr.cp = c / (c.std() + 1e-3)
        fr.dx = 0
        # общая яркость для «мерцания кадра»: по пикселям вне экрана (если включены полосы)
        g = cv2.resize(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (fr.vq.shape[1], fr.vq.shape[0]),
                       interpolation=cv2.INTER_AREA).astype(np.float32)
        if self.s["bands"]:
            hsq = cv2.resize(hs.astype(np.uint8), (g.shape[1], g.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
            other = ~hsq
            fr.lum = float(g[other].mean()) if other.mean() > 0.15 else None
        else:
            fr.lum = float(g.mean())
        # смена плана
        if self._prev_vq is not None and np.abs(fr.vq.astype(np.int16) - self._prev_vq).mean() > 30:
            self._shot += 1
        self._prev_vq = fr.vq.astype(np.int16)
        fr.shot = self._shot
        return fr

    def _mask(self, fr, frames):
        st = [f.vq for f in (frames[::2] if len(frames) > 9 else frames)]
        tmed = np.median(np.stack(st), axis=0).astype(np.float32)
        tmed = cv2.resize(tmed, (fr.vh.shape[1], fr.vh.shape[0]), interpolation=cv2.INTER_LINEAR)
        return fr.hs & (tmed >= self._tmed_min()) & (fr.vh.astype(np.float32) >= REL_MIN * tmed)

    def _measure(self, fr, m):
        Wd = m.shape[1]
        reg = self._region(m.shape)
        area = float(reg.sum()) if reg is not None else float(m.size)
        fr.frac = float(m.sum()) / max(area, 1.0)
        if reg is not None:
            cols_in = reg.any(axis=0)
            Wr = max(int(cols_in.sum()), 1)
        else:
            Wr = Wd
        p, ok = _row_median(fr.vh, m, ROW_MIN_FRAC * Wr)
        full = _fill(p, ok)
        if full is None:
            fr.prof = None
            return
        cols = []
        sw = Wd // STRIPS
        for i in range(STRIPS):
            sl = slice(i * sw, (i + 1) * sw if i < STRIPS - 1 else Wd)
            ps, oks = _row_median(fr.vh[:, sl], m[:, sl], 0.15 * sw)
            f = _fill(ps, oks, None)
            if f is None:
                f = full
            else:
                f = np.where(oks | (cv2.dilate(oks.astype(np.uint8).reshape(-1, 1), np.ones((9, 1))).ravel() > 0), f, full)
            cols.append(f)
        fr.prof = np.stack(cols, axis=1).astype(np.float32)

    def _gain(self, cur, window, ci):
        if cur.prof is None:
            return None
        idx = [i for i, f in enumerate(window) if f.prof is not None]
        if len(idx) < 3:
            return None
        lev = {i: _level(window[i].prof) for i in idx}

        def slow(i):
            near = [lev[j] for j in idx if abs(j - i) <= 3]
            return float(np.percentile(near, 85))
        norms = np.stack([window[i].prof / slow(i) for i in idx])
        ref = np.percentile(norms, PCT, axis=0).astype(np.float32) * slow(ci)
        ref = cv2.GaussianBlur(ref, (1, 0), sigmaX=0.1, sigmaY=6)
        g = ref / np.maximum(cur.prof, 1.0)
        g = 1.0 + np.maximum(g - 1.0 - DEADZONE, 0.0) * (1.0 + DEADZONE)
        g = np.clip(g, 1.0, self.s["ceiling"]).astype(np.float32)
        return cv2.GaussianBlur(g, (1, 0), sigmaX=0.1, sigmaY=1.5)

    def _flicker_gain(self, cur, window):
        if not self.s["flicker"] or cur.lum is None:
            return 1.0
        lums = [f.lum for f in window if f.shot == cur.shot and f.lum is not None]
        if len(lums) < 5:
            return 1.0
        ref = float(np.median(lums))
        r = ref / max(cur.lum, 1.0)
        if abs(r - 1.0) < 0.004:
            return 1.0
        return float(np.clip(1.0 + (r - 1.0) * self.s["flicker_strength"], 0.85, 1.18))

    # ---------- обработка центрального кадра окна
    def _process_center(self):
        window = list(self.buf)
        ci = self.center
        cur = window[ci]
        stats = {"frac": round(cur.frac, 3), "gain_max": 1.0, "flicker": 1.0, "active": False}
        work = cur.work
        H2, W2 = cur.vh.shape
        kmap = None
        wmap = None
        if self.s["bands"]:
            frac = float(np.mean([f.frac for f in window]))
            weight = smoothstep(frac, GATE_LO, GATE_HI) * self.s["strength"]
            lo, hi = max(0, ci - 4), min(len(window), ci + 5)
            motion = max(f.dx for f in window[lo:hi])
            weight *= 1.0 - smoothstep(motion, MOTION_LO, MOTION_HI)
            if weight > 0.01:
                g = self._gain(cur, window, ci)
                m = fill_holes(self._mask(cur, window))
                mf = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
                mf = cv2.GaussianBlur(mf, (0, 0), 1.2)
                if g is not None:
                    gmap = cv2.resize(g, (W2, H2), interpolation=cv2.INTER_LINEAR)
                    kmap = 1.0 + (gmap - 1.0) * mf * weight
                    stats["gain_max"] = round(float(g.max()), 3)
                    stats["active"] = True
                else:
                    gmap = np.ones((H2, W2), np.float32)
                if self.s["smooth"] > 0:
                    wmap = np.clip(self.s["smooth"] * (0.35 + 1.6 * (gmap - 1.0)), 0.0, 1.0) * mf * min(1.0, weight / max(self.s["strength"], 1e-3))
        gf = self._flicker_gain(cur, window)
        stats["flicker"] = round(gf, 4)

        if kmap is None and wmap is None and gf == 1.0:
            return cur.idx, cur.img, cur.img, stats

        out = work.astype(np.float32)
        if kmap is not None or gf != 1.0:
            k = kmap if kmap is not None else np.ones((H2, W2), np.float32)
            k = cv2.resize(k * gf, (work.shape[1], work.shape[0]), interpolation=cv2.INTER_LINEAR)
            out = cv2.multiply(out, cv2.merge([k, k, k]))
        if wmap is not None and float(wmap.max()) > 0.01:
            sigma = 0.5 + 1.3 * max(work.shape[0], work.shape[1]) / 1920.0
            blur = cv2.GaussianBlur(out, (0, 0), sigma)
            w = cv2.resize(wmap, (work.shape[1], work.shape[0]), interpolation=cv2.INTER_LINEAR)
            w3 = cv2.merge([w, w, w])
            out = out + (blur - out) * w3
        out = np.clip(out, 0, 255).astype(np.uint8) if work.dtype == np.uint8 else np.clip(out, 0, 65535).astype(np.uint16)
        if self.s["direction"] == "v":
            out = cv2.transpose(out)
        return cur.idx, cur.img, out, stats

    # ---------- поток
    def _add(self, img):
        fr = self._prepare(img)
        self.n_in += 1
        if self.buf:
            fr.dx = abs(h_shift(self.buf[-1].cp, fr.cp))
        self.buf.append(fr)
        tail = list(self.buf)[-(WIN + 1):]
        self._measure(fr, self._mask(fr, tail))

    def push(self, img):
        self._add(img)
        res = []
        # центр догоняет, пока впереди есть WIN кадров
        while self.center < len(self.buf) and len(self.buf) - 1 - self.center >= WIN:
            res.append(self._process_center())
            self.center += 1
            if self.center > WIN:
                self.buf.popleft(); self.center -= 1
        return res

    # ---------- превью: анализ один раз, рендер любого кадра быстро
    def analyze_list(self, frames):
        """Подготовить и замерить все кадры (без рендера). Возвращает список для render_index."""
        prepared = []
        for img in frames:
            fr = self._prepare(img)
            self.n_in += 1
            if prepared:
                fr.dx = abs(h_shift(prepared[-1].cp, fr.cp))
            prepared.append(fr)
            tail = prepared[-(WIN + 1):]
            self._measure(fr, self._mask(fr, tail))
        return prepared

    def render_index(self, prepared, k):
        lo = max(0, k - WIN)
        self.buf = deque(prepared[lo:k + WIN + 1])
        self.center = k - lo
        return self._process_center()

    def flush(self):
        res = []
        while self.center < len(self.buf):
            res.append(self._process_center())
            self.center += 1
            if self.center > WIN:
                self.buf.popleft(); self.center -= 1
        return res


# ---------------------------------------------------------------- цепочка фильтров
class Chain:
    """Полосы и мерцание -> улучшение картинки. Результат: (index, исходный, обработанный, stats)."""

    def __init__(self, settings, profile=None, out16=False):
        self.s = settings_from(settings)
        self.p = Processor(self.s) if (self.s["bands"] or self.s["flicker"]) else None
        self.e = enhance.Enhancer(self.s, self.s["profile"] or profile, out16) if enhance.active(self.s) else None
        self.n = 0

    @property
    def lead(self):
        """Сколько кадров вокруг нужно фильтрам."""
        return (2 * WIN if self.p else 0) + (self.e.delay if self.e else 0)

    def _pass(self, items, flush=False):
        if self.e is None:
            return items
        res = []
        for i, a, b, st in items:
            res += self.e.push(b, (i, a, st))
        if flush:
            res += self.e.flush()
        return [(x[0], x[1], out, x[2]) for _, _, out, x in res]

    def push(self, img):
        items = self.p.push(img) if self.p else [(self.n, img, img, {})]
        self.n += 1
        return self._pass(items)

    def flush(self):
        return self._pass(self.p.flush() if self.p else [], True)


# ---------------------------------------------------------------- видео
MATRIX = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020", "bt2020c": "bt2020",
          "smpte240m": "smpte240m", "fcc": "fcc"}
SPACE = {"bt709": "bt709", "bt601": "smpte170m", "bt2020": "bt2020nc"}
NICE = {23.98: (24000, 1001), 23.976: (24000, 1001), 29.97: (30000, 1001), 47.95: (48000, 1001),
        59.94: (60000, 1001), 119.88: (120000, 1001)}


def _rate(txt):
    v = float(txt[:-1]) * 1000 if txt.endswith("k") else float(txt)
    for k, f in NICE.items():
        if abs(v - k) < 0.006:
            return Fraction(*f)
    return Fraction(v).limit_denominator(1001)


def probe(path):
    """Свойства видео — из вывода ffmpeg (ffprobe в комплекте нет)."""
    r = _run([get_ffmpeg(), "-hide_banner", "-i", path], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t = r.stderr.decode("utf-8", "replace")
    m = re.search(r"Stream #0:\d+[^\n]*?: Video: ([^\n]*)", t)
    if not m:
        raise ValueError("Не удалось прочитать видео: " + ((t.strip().splitlines() or [""])[-1])[-200:])
    v = m.group(1)
    size = re.search(r"[ ,](\d{2,5})x(\d{2,5})(?=[ ,\n]|$)", v)
    if not size:
        raise ValueError("Не удалось определить размер кадра")
    W, H = int(size.group(1)), int(size.group(2))
    block = t[m.start():]
    nxt = block.find("Stream #", 10)
    rot = re.search(r"rotation of (-?[\d.]+)", block[:nxt if nxt > 0 else None])
    if rot and int(round(abs(float(rot.group(1))))) % 180 == 90:
        W, H = H, W
    avg, tbr = re.search(r"([\d.]+k?) fps", v), re.search(r"([\d.]+k?) tbr", v)
    a = _rate(avg.group(1)) if avg else None
    b = _rate(tbr.group(1)) if tbr else None
    fps = b if b and 0 < b <= 240 else a
    if not fps:
        fps = Fraction(25)
    vfr = bool(a and b and abs(float(a) - float(fps)) / float(fps) > 0.002)
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t)
    dur = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else 0.0
    codec = v.split()[0].strip(",")
    pf = re.search(r"\b((?:yuvj?|yuva|gbrp|rgb|bgr|rgba|bgra|gray|p0|nv|y2|x2)[a-z0-9]*)(?:\(([^)]*)\))?", v[len(codec):])
    pix, extra = (pf.group(1), pf.group(2) or "") if pf else ("", "")
    bits = 8
    q = re.search(r"p(\d\d)(?:le|be)?$", pix)
    if q:
        bits = int(q.group(1))
    elif pix.startswith(("p010", "y210", "x2")):
        bits = 10
    elif pix.startswith(("rgb48", "bgr48", "gray16", "p016")):
        bits = 16
    parts = [x.strip() for x in extra.split(",")]
    rng = "pc" if "pc" in parts or pix.startswith("yuvj") else "tv"
    prim = trc = space = ""
    for x in parts:
        if "/" in x:
            space, prim, trc = (x.split("/") + ["", ""])[:3]
        elif x in MATRIX:
            space = prim = trc = x
    space, prim, trc = ["" if x in ("unknown", "reserved") else x for x in (space, prim, trc)]
    if trc in ("bt2020nc", "bt2020c"):
        trc = "bt2020-10"
    if prim in ("bt2020nc", "bt2020c"):
        prim = "bt2020"
    matrix = MATRIX.get(space) or ("bt709" if H >= 720 or W >= 1280 else "bt601")
    kb = re.search(r"(\d+) kb/s", v) or re.search(r"bitrate: (\d+) kb/s", t)
    tc = re.search(r"timecode\s*:\s*(\d\d:\d\d:\d\d[:;]\d\d)", t)
    sar = re.search(r"SAR (\d+):(\d+)", v)
    return {"w": W, "h": H, "fps": float(fps), "fps_num": fps.numerator, "fps_den": fps.denominator, "duration": dur,
            "frames": int(round(dur * float(fps))), "vfr": vfr, "vcodec": codec, "bits": bits, "matrix": matrix,
            "range": rng, "space": space, "prim": prim, "trc": trc, "vkbps": int(kb.group(1)) if kb else 0,
            "interlaced": any(x in ("top first", "bottom first", "top coded first (swapped)", "bottom coded first (swapped)") for x in parts),
            "tc": tc.group(1) if tc else None, "audio": bool(re.search(r"Stream #0:\d+[^\n]*: Audio:", t)),
            "sar": sar.group(1) + "/" + sar.group(2) if sar and sar.group(1) != sar.group(2) else None}


def _in_filter(info, deep):
    vf = []
    if info["interlaced"]:
        vf.append("yadif=mode=send_frame:deint=interlaced")
    if info["vfr"]:
        vf.append("fps=%d/%d" % (info["fps_num"], info["fps_den"]))
    vf.append("scale=in_color_matrix=%s:in_range=%s:flags=accurate_rnd+full_chroma_int+full_chroma_inp" % (info["matrix"], info["range"]))
    vf.append("format=" + ("bgr48le" if deep else "bgr24"))
    return ",".join(vf)


def open_decoder(path, info, k0=0, count=None, deep=False):
    """ffmpeg, который отдаёт кадры начиная с номера k0."""
    cmd = [get_ffmpeg(), "-nostdin", "-loglevel", "error", "-threads", "0"]
    if k0 > 0:
        cmd += ["-ss", "%.6f" % ((k0 - 0.5) * info["fps_den"] / info["fps_num"])]
    cmd += ["-i", path, "-map", "0:v:0", "-an", "-sn", "-dn", "-vf", _in_filter(info, deep)]
    if count:
        cmd += ["-frames:v", str(int(count))]
    cmd += ["-f", "rawvideo", "-"]
    return _popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=info["w"] * info["h"] * 6)


def iter_frames(p, info, deep=False):
    H, W = info["h"], info["w"]
    fs = W * H * (6 if deep else 3)
    while True:
        raw = p.stdout.read(fs)
        if len(raw) < fs:
            return
        yield np.frombuffer(raw, np.uint16 if deep else np.uint8).reshape(H, W, 3)


def read_frames(path, k0, count, info):
    """Прочитать count кадров (8 бит) начиная с кадра k0."""
    p = open_decoder(path, info, k0, count)
    try:
        return list(iter_frames(p, info))
    finally:
        p.kill()
        p.wait()


def sample_frames(path, info, n=5, lo=0, hi=None):
    """n кадров, равномерно по видео (или по куску lo..hi)."""
    hi = info["frames"] - 1 if hi is None else hi
    hi = max(min(hi, info["frames"] - 1), lo)
    out = []
    for i in sorted({int(lo + (hi - lo) * (j + 0.5) / n) for j in range(n)}):
        out += read_frames(path, i, 1, info)
    return out


def analyze(path, info, lo=0, hi=None):
    """Автоподбор: профиль шума, следы сжатия, есть ли полосы LED-экрана."""
    fr = sample_frames(path, info, 5, lo, hi)
    if not fr:
        raise ValueError("Не удалось прочитать кадры")
    r = enhance.suggest(info, fr)
    hi = info["frames"] - 1 if hi is None else hi
    mid = max(lo, (lo + hi) // 2 - WIN)
    seq = read_frames(path, mid, 2 * WIN + 1, info)
    r["settings"].update(bands=False, direction="h")
    best = 1.06
    if len(seq) > WIN:
        for d in ("h", "v"):
            p = Processor({"bands": True, "direction": d})
            st = p.render_index(p.analyze_list(seq), len(seq) // 2)[3]
            if st["active"] and st["frac"] >= 0.14 and st["gain_max"] > best + (0.05 if d == "v" else 0):
                best = st["gain_max"]
                r["settings"].update(bands=True, direction=d)
    r["bands"] = round(best, 2) if r["settings"]["bands"] else None
    return r


_HW_CACHE = {}


def hw_encoder():
    """Аппаратный H.264-кодировщик, если он реально работает на этой машине."""
    if "h264" in _HW_CACHE:
        return _HW_CACHE["h264"]
    cand = []
    if sys.platform.startswith("win"):
        cand = ["h264_nvenc", "h264_qsv", "h264_amf"]
    elif sys.platform == "darwin":
        cand = ["h264_videotoolbox"]
    ff = get_ffmpeg()
    found = None
    for c in cand:
        try:
            r = _run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "color=c=gray:s=640x360:d=0.2",
                      "-c:v", c, "-f", "null", "-"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            if r.returncode == 0:
                found = c
                break
        except Exception:
            pass
    _HW_CACHE["h264"] = found
    return found


def _venc(fmt, W, H):
    if fmt in ("prores", "prores_lt"):
        return ["-c:v", "prores_ks", "-profile:v", "3" if fmt == "prores" else "1", "-vendor", "apl0"], "yuv422p10le", \
               ["-c:a", "pcm_s16le"], ".mov"
    br = "%dM" % max(20, int(60 * (W * H) / (1920 * 1080)))
    hw = hw_encoder()
    if hw == "h264_nvenc":
        v = ["-c:v", hw, "-preset", "p5", "-rc", "vbr", "-cq", "16", "-b:v", br, "-maxrate", br]
    elif hw:
        v = ["-c:v", hw, "-b:v", br]
    else:
        v = ["-c:v", "libx264", "-preset", "fast", "-crf", "14"]
    return v, "yuv420p", ["-c:a", "aac", "-b:a", "320k"], ".mp4"


def open_encoder(path, info, fps, fmt, deep, audio=None):
    """audio — файл, из которого сразу взять звук и таймкод (без второго прохода и второй копии на диске)."""
    vargs, pix, aargs, _ = _venc(fmt, info["w"], info["h"])
    vf = ["scale=out_color_matrix=%s:out_range=tv:flags=accurate_rnd+full_chroma_int" % info["matrix"], "format=" + pix]
    if info["w"] % 2 or info["h"] % 2:
        vf.insert(0, "pad=ceil(iw/2)*2:ceil(ih/2)*2")
    if info["sar"]:
        vf.append("setsar=" + info["sar"])
    tags = ["-color_range", "tv", "-colorspace", info["space"] or SPACE.get(info["matrix"], "bt709")]
    known = info["matrix"] == "bt709"
    if info["prim"] or known:
        tags += ["-color_primaries", info["prim"] or "bt709"]
    if info["trc"] or known:
        tags += ["-color_trc", info["trc"] or "bt709"]
    mov = ["-movflags", "+write_colr"]
    src, maps = [], []
    if audio:
        src = ["-i", audio]
        maps = ["-map", "0:v:0", "-map", "1:a?"] + aargs
        if info["tc"]:
            maps += ["-timecode", info["tc"]]
    return _popen([get_ffmpeg(), "-nostdin", "-y", "-loglevel", "error", "-f", "rawvideo",
                   "-pix_fmt", "bgr48le" if deep else "bgr24", "-s", "%dx%d" % (info["w"], info["h"]),
                   "-r", "%d/%d" % (fps.numerator, fps.denominator), "-i", "-"] + src + maps + ["-vf", ",".join(vf)]
                  + vargs + tags + mov + [path], stdin=subprocess.PIPE, stderr=subprocess.PIPE)


def output_size(fmt, info, fps, sec):
    """Примерный размер результата, байт."""
    k = info["w"] * info["h"] / 2073600
    mbit = max(20, 60 * k) if fmt == "mp4" else (220 if fmt == "prores" else 102) * k * fps / 29.97
    return mbit * 125000 * sec


def output_name(inp, settings, fmt="mp4"):
    ext = ".mov" if fmt.startswith("prores") else ".mp4"
    base = os.path.splitext(inp)[0] + "_uRub"
    cand, n = base + ext, 2
    while os.path.exists(cand):
        cand = base + "_%d" % n + ext
        n += 1
    return cand


# ---------------------------------------------------------------- обработка
TICKS = 254016000000            # тики Premiere в секунде


class ProcessError(Exception):
    pass


def clip_positions(clip, info):
    """Номер кадра исходника для каждого кадра клипа на таймлайне Premiere.

    clip: in_ticks, out_ticks, timeline_ticks, seq_frame_ticks, speed, interp_fps, reversed."""
    if clip.get("reversed"):
        raise ProcessError("Клип проигрывается назад. Для него выберите «Весь исходник».")
    native = Fraction(info["fps_num"], info["fps_den"])
    fi = float(clip.get("interp_fps") or 0)
    fi = _rate("%.3f" % fi) if fi > 0 and abs(fi - float(native)) / float(native) > 0.0005 else native
    ft = int(float(clip["seq_frame_ticks"]))
    seq = Fraction(TICKS, ft)
    speed = Fraction(abs(float(clip.get("speed") or 1))).limit_denominator(100000)
    n = max(1, int(round(int(float(clip["timeline_ticks"])) / ft)))
    x0 = Fraction(int(float(clip["in_ticks"])), TICKS) * fi
    step = speed * fi / seq
    last = max(0, info["frames"] - 1)
    return [min(max(int(math.floor(float(x0 + j * step) + 1e-3)), 0), last) for j in range(n)], seq


def process_file(inp, out, settings, fmt="mp4", clip=None, progress=None, cancel=None, profile=None):
    """Обработать файл целиком (со звуком) или клип таймлайна (clip, только картинка).
    progress(done, total, speed_fps); cancel() -> True — остановить. Возвращает dict с итогом."""
    info = probe(inp)
    s = settings_from(settings)
    fps = Fraction(info["fps_num"], info["fps_den"])
    pos, k0, count = None, 0, None
    if clip:
        pos, fps = clip_positions(clip, info)
    deep_in = info["bits"] > 8
    if (s["denoise"] or s["compress"] > 0) and not s["profile"] and profile is None:
        profile = enhance.measure_profile(sample_frames(inp, info, 5, pos[0] if pos else 0, pos[-1] if pos else None))
    out16 = fmt.startswith("prores")
    chain = Chain(s, profile, out16)
    deep_out = deep_in or (out16 and chain.e is not None)
    if pos:
        k0 = max(0, pos[0] - chain.lead)
        count = pos[-1] - k0 + chain.lead + 1
    total = len(pos) if pos else info["frames"]
    ext = _venc(fmt, info["w"], info["h"])[3]
    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    need, free = output_size(fmt, info, float(fps), total / float(fps)), shutil.disk_usage(folder).free
    if need > free:
        raise ProcessError("Не хватит места на диске: нужно примерно %d ГБ, свободно %d ГБ. Выберите формат поменьше или кусок покороче."
                           % (round(need / 1e9) or 1, free // 1e9))
    tmp = out + ".part" + ext
    dec = open_decoder(inp, info, k0, count, deep_in)
    enc = open_encoder(tmp, info, fps, fmt, deep_out, None if clip or not (info["audio"] or info["tc"]) else inp)
    st = {"written": 0, "last": 0.0, "frame": None}
    t0 = time.time()
    cancelled, err = False, None

    def write(b):
        enc.stdin.write(np.ascontiguousarray(b).data)
        st["written"] += 1

    def emit(items):
        for i, _, b, _ in items:
            if deep_out and b.dtype == np.uint8:
                b = cv2.multiply(b, 257.0, dtype=cv2.CV_16U)
            if pos is None:
                write(b)
            else:
                while st["written"] < len(pos) and pos[st["written"]] == k0 + i:
                    write(b)
            st["frame"] = b
        now = time.time()
        if progress and now - st["last"] > 0.4:
            st["last"] = now
            progress(st["written"], total, st["written"] / max(now - t0, 1e-3))

    try:
        for img in iter_frames(dec, info, deep_in):
            if cancel and cancel():
                cancelled = True
                break
            emit(chain.push(img))
            if pos and st["written"] >= len(pos):
                break
        if not cancelled:
            emit(chain.flush())
            while pos and st["frame"] is not None and st["written"] < len(pos):   # файл оказался короче клипа
                write(st["frame"])
            if st["frame"] is None:
                err = "Не удалось прочитать кадры исходника"
    except (BrokenPipeError, OSError) as e:
        err = "Ошибка записи: %s" % e
    except Exception:
        for p in (dec, enc):
            p.kill()
        enc.wait()
        _rm(tmp)
        raise
    dec.kill()
    dec.wait()
    if cancelled:
        enc.kill()
        enc.wait()
        _rm(tmp)
        return {"ok": False, "cancelled": True}
    try:
        enc.stdin.close()
    except Exception:
        pass
    msg = enc.stderr.read().decode("utf-8", "ignore")[-400:]
    enc.wait()
    if enc.returncode != 0 or err:
        _rm(tmp)
        return {"ok": False, "error": msg.strip() or err or "Ошибка кодирования"}

    os.replace(tmp, out)
    if progress:
        progress(st["written"], st["written"], st["written"] / max(time.time() - t0, 1e-3))
    return {"ok": True, "out": out, "frames": st["written"], "seconds": round(time.time() - t0, 1)}


def _rm(p):
    for _ in range(5):
        try:
            os.remove(p)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.2)
