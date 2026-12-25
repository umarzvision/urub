# -*- coding: utf-8 -*-
"""
uRub — улучшение картинки: шум от нехватки света и следы сильного сжатия.

Порядок работы для каждого кадра:
  1. профиль шума — сколько шума в кадре по крупности зерна, по яркости и по цвету
     (сам, по самым ровным участкам, или по участку, который указал пользователь);
  2. временной фильтр — соседние кадры совмещаются по движению и усредняются там,
     где они действительно совпали (настоящие детали при этом не теряются);
  3. пространственный фильтр — остаток шума убирается отдельно в каждом диапазоне
     крупности: мелкое, среднее, крупное зерно и пятна;
  4. чистка сжатия — «комары» вокруг контуров, квадраты, ступеньки на градиентах;
  5. резкость — только по уже очищенным деталям, шум не поднимается.

Внутри — float32, шкала 0..255, каналы YCrCb; цвет считается в половинном размере.
Поддерживаются кадры uint8 и uint16.
"""
from collections import deque

import cv2
import numpy as np

LEVELS = 4          # диапазоны крупности для яркости
CLEVELS = 4         # для цвета (от половинного размера)
CURVE_X = np.array([0, 16, 32, 56, 88, 128, 176, 224, 255], np.float32)

DEFAULTS = {
    "denoise": False,        # фильтр шума
    "temporal": 0.8,         # сила временного фильтра 0..1
    "radius": 2,             # сколько соседних кадров с каждой стороны: 1..4
    "spatial": 0.5,          # сила пространственного фильтра 0..1
    "luma": 1.0,             # яркостный шум 0..1.5
    "chroma": 1.0,           # цветной шум 0..1.5
    "grain": [1.0, 1.0, 1.0],  # мелкое / среднее / крупное зерно 0..2
    "sharpen": 0.15,         # резкость 0..1
    "dust": False,           # битые пиксели, пыль, точки
    "compress": 0.0,         # чистка сжатия 0..1
    "noise_region": None,    # ровный участок для профиля [x0, y0, x1, y1], доли 0..1
    "profile": None,         # готовый профиль шума (иначе считается по видео)
    "neural": 0.0,           # восстановление деталей нейросетью 0..1
}


def clean_settings(s):
    def f(k, lo, hi):
        try:
            s[k] = float(min(max(float(s[k]), lo), hi))
        except (TypeError, ValueError):
            s[k] = DEFAULTS[k]
    for k, lo, hi in (("temporal", 0, 1), ("spatial", 0, 1), ("luma", 0, 1.5), ("chroma", 0, 1.5),
                      ("sharpen", 0, 1), ("compress", 0, 1), ("neural", 0, 1)):
        f(k, lo, hi)
    try:
        s["radius"] = int(min(max(int(s["radius"]), 1), 4))
    except (TypeError, ValueError):
        s["radius"] = 2
    g = s.get("grain") or [1, 1, 1]
    s["grain"] = [float(min(max(float(x), 0.0), 2.0)) for x in (list(g) + [1, 1, 1])[:3]]
    s["denoise"] = bool(s["denoise"])
    s["dust"] = bool(s["dust"])
    r = s.get("noise_region")
    if r:
        x0, y0, x1, y1 = [float(min(max(t, 0.0), 1.0)) for t in r]
        x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
        s["noise_region"] = [x0, y0, x1, y1] if (x1 - x0) > 0.005 and (y1 - y0) > 0.005 else None
    if not (isinstance(s.get("profile"), dict) and s["profile"].get("y") and s["profile"].get("c")):
        s["profile"] = None
    return s


def active(s):
    return bool(s["denoise"] or s["dust"] or s["compress"] > 0.001 or s["sharpen_on"] or s["neural"] > 0.001)


# ---------------------------------------------------------------- цвет
def _split(img):
    """BGR (8/16 бит) -> Y (полный размер), C (Cr, Cb в половинном размере, ноль в центре)."""
    ycc = cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb)
    k = 1.0 if img.dtype == np.uint8 else 1.0 / 257.0
    y = cv2.extractChannel(ycc, 0)
    y = cv2.multiply(y, k, dtype=cv2.CV_32F)
    h, w = img.shape[:2]
    c = cv2.merge([cv2.extractChannel(ycc, 1), cv2.extractChannel(ycc, 2)])
    c = cv2.resize(c, ((w + 1) // 2, (h + 1) // 2), interpolation=cv2.INTER_AREA).astype(np.float32) * k - 128.0
    return ycc, y, c


def _join(img, y, dc, dither=None, out16=False, c0=None, csig=0.0):
    """Собрать кадр: новая яркость y, поправка цвета dc (в половинном размере)."""
    h, w = img.shape[:2]
    if img.dtype == np.uint8:
        src = img.astype(np.float32)
    else:
        src = cv2.multiply(img, 1.0 / 257.0, dtype=cv2.CV_32FC3)
    ycc = cv2.cvtColor(src * (1 / 255.0), cv2.COLOR_BGR2YCrCb)
    cr, cb = cv2.extractChannel(ycc, 1), cv2.extractChannel(ycc, 2)
    d = cv2.resize(dc, (w, h), interpolation=cv2.INTER_LINEAR) * (1 / 255.0)
    planes = [cr + d[..., 0], cb + d[..., 1]]
    if csig > 0.05:
        # 4:2:2 и 4:4:4: самая мелкая цветная рябь, которой нет в половинном размере
        u = cv2.resize(c0, (w, h), interpolation=cv2.INTER_LINEAR) * (1 / 255.0) + 0.5
        n2 = 1.6 * (csig / 255.0) ** 2
        for i, p in enumerate((cr, cb)):
            r = cv2.subtract(p, u[..., i])
            g = cv2.max(cv2.subtract(1.0, cv2.divide(n2, cv2.blur(cv2.multiply(r, r), (5, 5)) + 1e-9)), 0)
            planes[i] = planes[i] + cv2.multiply(r, g - 1.0)
    yy = y * (1 / 255.0)
    out = cv2.cvtColor(cv2.merge([yy] + planes), cv2.COLOR_YCrCb2BGR)
    if img.dtype == np.uint8 and not out16:
        if dither is not None:       # лёгкий шум вместо ступенек при округлении до 8 бит
            out = out * 255.0 + dither[:h, :w, None]
            return np.clip(out + 0.5, 0, 255).astype(np.uint8)
        return cv2.convertScaleAbs(cv2.max(out, 0), alpha=255.0)
    return np.clip(out * 65535.0 + 0.5, 0, 65535).astype(np.uint16)


# ---------------------------------------------------------------- пирамида
def _bands(x, n):
    bands = []
    g = x
    for _ in range(n):
        if min(g.shape[:2]) < 8:
            break
        d = cv2.pyrDown(g)
        bands.append(cv2.subtract(g, cv2.pyrUp(d, dstsize=(g.shape[1], g.shape[0]))))
        g = d
    return bands, g


def _rebuild(bands, base):
    g = base
    for b in reversed(bands):
        g = cv2.add(cv2.pyrUp(g, dstsize=(b.shape[1], b.shape[0])), b)
    return g


# ---------------------------------------------------------------- профиль шума
def _block_std(b, n):
    """Среднеквадратичное значение полосы по блокам n×n."""
    h, w = b.shape[:2]
    bh, bw = h // n, w // n
    if bh < 1 or bw < 1:
        return None
    e = cv2.multiply(b[:bh * n, :bw * n], b[:bh * n, :bw * n])
    e = cv2.resize(e, (bw, bh), interpolation=cv2.INTER_AREA)
    return np.sqrt(np.maximum(e, 0))


def measure_profile(frames, region=None):
    """Профиль шума по нескольким кадрам.

    y — уровень шума яркости по диапазонам крупности, c — цвета, curve — как шум зависит
    от яркости участка, box — ровный участок, по которому шум виден лучше всего."""
    ys, cs, cur = [], [], []
    box, best = None, 1e9
    for img in frames:
        _, y, c = _split(img)
        H, W = y.shape
        if region:
            x0, y0, x1, y1 = region
            ry = y[int(y0 * H):max(int(y1 * H), int(y0 * H) + 16), int(x0 * W):max(int(x1 * W), int(x0 * W) + 16)]
            h2, w2 = c.shape[:2]
            rc = c[int(y0 * h2):max(int(y1 * h2), int(y0 * h2) + 8), int(x0 * w2):max(int(x1 * w2), int(x0 * w2) + 8)]
            by, _ = _bands(ry, LEVELS)
            bc, _ = _bands(rc, CLEVELS)
            v = [float(np.sqrt(np.median(b * b) / 0.455)) for b in by]
            vc = [float(np.sqrt(np.median(b * b) / 0.455)) for b in bc]
            ys.append(v + [v[-1] * 0.6] * (LEVELS - len(v)))
            cs.append(vc + [vc[-1] * 0.6] * (CLEVELS - len(vc)))
            cur.append((float(ry.mean()), ys[-1][0]))
            continue
        bn = 32
        mean = cv2.resize(y[:H // bn * bn, :W // bn * bn], (W // bn, H // bn), interpolation=cv2.INTER_AREA)
        ok = (mean > 6) & (mean < 246)
        if ok.sum() < 20:
            continue
        by, _ = _bands(y, LEVELS)
        bc, _ = _bands(c, CLEVELS)
        v, score = [], np.zeros_like(mean)
        for i, b in enumerate(by):
            s = _block_std(b, max(bn >> i, 1))
            s = cv2.resize(s, (mean.shape[1], mean.shape[0]), interpolation=cv2.INTER_NEAREST)
            v.append(float(np.percentile(s[ok], 15)))
            score += s / max(v[-1], 0.05)
            if i == 0:
                s0 = s
        ys.append(v)
        vc = []
        for i, b in enumerate(bc):
            s = np.maximum(*[_block_std(b[..., k], max(16 >> i, 1)) for k in (0, 1)])
            vc.append(float(np.percentile(s, 15)))
        cs.append(vc)
        score[~ok] = 1e9
        k = int(np.argmin(cv2.blur(score, (3, 3), borderType=cv2.BORDER_REPLICATE)))
        if score.flat[k] < best:
            best = float(score.flat[k])
            r, q = divmod(k, mean.shape[1])
            box = [max((q - 1) * bn / W, 0), max((r - 1) * bn / H, 0), min((q + 2) * bn / W, 1), min((r + 2) * bn / H, 1)]
        for lo, hi in zip(CURVE_X[:-1], CURVE_X[1:]):
            m = ok & (mean >= lo) & (mean < hi)
            if m.sum() >= 12:
                cur.append((float(mean[m].mean()), float(np.percentile(s0[m], 20))))
    if not ys:
        return {"y": [0.0] * LEVELS, "c": [0.0] * CLEVELS, "curve": [1.0] * len(CURVE_X), "box": None, "level": 0.0}
    y = np.median(np.array(ys), axis=0)
    c = np.median(np.array(cs), axis=0)
    curve = np.ones(len(CURVE_X), np.float32)
    if not region and len(cur) >= 3 and y[0] > 0.3:
        p = np.array(sorted(cur), np.float32)
        d = np.abs(CURVE_X[:, None] - p[None, :, 0])
        wt = np.exp(-(d / 22.0) ** 2) + 1e-4 * np.exp(-d / 40.0)
        curve = (wt * p[None, :, 1]).sum(1) / wt.sum(1) / y[0]
        curve = np.clip(curve, 0.4, 3.0)
    # уровень «на глаз» — там, где шум в кадре заметнее всего, а не в самых тёмных местах
    seen = float(np.max(curve[1:7])) if not region else 1.0
    return {"y": [round(float(t), 3) for t in y], "c": [round(float(t), 3) for t in c],
            "curve": [round(float(t), 3) for t in curve], "box": box if not region else list(region),
            "level": round(float(np.sqrt((y ** 2).sum())) * seen, 2),
            "mean": round(float(np.mean([t[0] for t in cur])), 1) if cur else 0.0}


def measure_blockiness(frames):
    """Насколько видны следы сжатия (0..1): скачки на сетке 8×8 относительно соседних строк."""
    r = []
    for img in frames:
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        g = g.astype(np.float32) * (1.0 if img.dtype == np.uint8 else 1 / 257.0)
        for a in (g, g.T):
            d = np.abs(a[:, 1:] - a[:, :-1])
            d = np.minimum(d, 12.0).mean(axis=0)
            n = len(d) // 8 * 8
            ph = d[:n].reshape(-1, 8).mean(axis=0)
            k = int(ph.argmax())
            rest = np.delete(ph, k)
            r.append((ph[k] - rest.mean()) / (rest.mean() + 0.15))
    return float(np.clip(np.median(r) * 2.5, 0, 1)) if r else 0.0


def noise_label(level):
    if level < 0.9:
        return "почти нет"
    if level < 2.0:
        return "слабый"
    if level < 4.0:
        return "заметный"
    if level < 7.0:
        return "сильный"
    return "очень сильный"


def suggest(info, frames):
    """Подобрать настройки по видео: уровень шума, следы сжатия, битрейт."""
    p = measure_profile(frames)
    lv = p["level"]
    bl = measure_blockiness(frames)
    kbps = float(info.get("vkbps") or 0)
    px = info["w"] * info["h"] * max(info["fps"], 1)
    bpp = kbps * 1000.0 / px if kbps and px else None
    if info.get("vcodec") in ("hevc", "av1", "vp9") and bpp:
        bpp *= 1.6
    low = 0.0 if bpp is None else float(np.clip((0.085 - bpp) / 0.065, 0, 1))
    if info.get("vcodec") not in ("mpeg4", "mpeg2video", "mpeg1video", "mjpeg", "h263", "flv1", "msmpeg4v3", "wmv2"):
        bl *= 0.5          # у H.264 / HEVC свой сглаживатель квадратов — сетка почти ничего не говорит
    comp = max(low, bl * 0.7)
    t, r, sp = (0.6, 2, 0.35) if lv < 1.5 else (0.8, 2, 0.5) if lv < 6 else (1.0, 3, 0.75)   # Мягко / Средне / Сильно
    s = {"denoise": lv >= 0.7, "temporal": t, "radius": r, "spatial": sp, "luma": 1.0, "chroma": 1.0,
         "grain": [1.0, 1.0, 1.0], "sharpen": 0.15 if lv < 4 else 0.2,
         "compress": round(0.3 + 0.5 * comp, 2) if comp > 0.15 else 0.0, "dust": False}
    return {"settings": s, "profile": p, "noise": noise_label(lv), "level": lv,
            "compression": round(comp, 2), "bpp": None if bpp is None else round(bpp, 4)}


# ---------------------------------------------------------------- фильтр
class _F:
    __slots__ = ("idx", "img", "ycc", "y", "c", "yh", "fl", "extra")


class Enhancer:
    """Кадры подаются по одному (push), результат выходит с задержкой radius кадров.
    Результат — список (index, исходный, обработанный, extra)."""

    def __init__(self, settings, profile=None, out16=False):
        self.s = settings
        self.out16 = out16
        self.p = profile or settings.get("profile") or {"y": [0] * LEVELS, "c": [0] * CLEVELS, "curve": [1] * len(CURVE_X)}
        s = self.s
        self.temporal = (s["denoise"] and s["temporal"] > 0.01) or s["compress"] > 0.01 or s["dust"]
        self.R = s["radius"] if self.temporal else 0
        if self.temporal and not s["denoise"]:
            self.R = 1 if s["compress"] <= 0.01 else 2
        self.buf = deque()
        self.center = 0
        self.n = 0
        self.dis = None
        self.grid = None
        self._dither = None
        self._net = None
        self.curve = np.interp(np.arange(256, dtype=np.float32), CURVE_X,
                               np.array(self.p.get("curve") or [1] * len(CURVE_X), np.float32)).astype(np.float32)
        y = np.array(self.p["y"], np.float32)
        # шум после уменьшения в 2 раза — всё, кроме самой мелкой полосы
        self.sig_h = float(np.sqrt((y[1:] ** 2).sum() + 1e-6))
        self.sig_ch = float(np.sqrt((np.array(self.p["c"], np.float32) ** 2).sum() + 1e-6))

    @property
    def delay(self):
        return self.R

    # ---------- вспомогательное
    def _noise_at(self, y):
        """Карта множителя шума по яркости участка."""
        return cv2.LUT(cv2.convertScaleAbs(cv2.blur(y, (5, 5))), self.curve)

    def _prep(self, idx, img, extra):
        f = _F()
        f.idx, f.img, f.extra = idx, img, extra
        f.ycc, f.y, f.c = _split(img)
        f.ycc = None
        if self.s["dust"]:
            f.y = self._hot(f.y)
        h, w = f.y.shape
        f.yh = cv2.resize(f.y, ((w + 1) // 2, (h + 1) // 2), interpolation=cv2.INTER_AREA)
        f.fl = None
        if self.R:
            # картинка для поиска движения: уменьшенная и сглаженная по уровню шума
            sc = 1.0 if max(f.yh.shape) <= 1000 else 1000.0 / max(f.yh.shape)
            t = f.yh if sc == 1.0 else cv2.resize(f.yh, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
            sg = 0.7 + min(self.sig_h * 0.18, 1.6)
            t = cv2.GaussianBlur(t, (0, 0), sg)
            # тёмное видео: поднимаем контраст, иначе движение в тенях не находится
            t = cv2.pow(cv2.max(t, 0) * (1 / 255.0), 0.6) * 255.0
            f.fl = cv2.convertScaleAbs(t)
        return f

    def _flow(self, a, b):
        if self.dis is None:
            self.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
            self.dis.setVariationalRefinementIterations(3)
        return self.dis.calc(a.fl, b.fl, None)

    def _maps(self, flow, shape):
        """Поле движения -> карты remap нужного размера."""
        h, w = shape
        fh, fw = flow.shape[:2]
        fl = cv2.resize(flow, (w, h), interpolation=cv2.INTER_LINEAR)
        fx = cv2.extractChannel(fl, 0) * (w / fw)
        fy = cv2.extractChannel(fl, 1) * (h / fh)
        key = (h, w)
        if self.grid is None:
            self.grid = {}
        if key not in self.grid:
            gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
            self.grid[key] = (gx, gy)
        gx, gy = self.grid[key]
        return cv2.add(gx, fx), cv2.add(gy, fy)

    # ---------- время
    def _temporal(self, cur, others):
        s = self.s
        h, w = cur.y.shape
        hh, wh = cur.yh.shape
        st = s["temporal"] if s["denoise"] else 0.0
        cm = s["compress"]
        ycur, ccur = cur.y, cur.c
        warped = []
        nz = self._noise_at(cur.yh)
        base = max(self.sig_h * 1.1 * (1.0 if s["denoise"] else 0.0), 0.35 + 1.6 * cm)
        inv = cv2.divide(1.0, cv2.pow(nz * base, 2.0) * 2.0)
        cbase = max(self.sig_ch * 1.1 * (1.0 if s["denoise"] else 0.0), 0.35 + 1.2 * cm)
        invc = cv2.divide(1.0, cv2.pow(nz * cbase, 2.0) * 2.0)
        hs = 0.25 + 0.95 * max(st, 0.7 * cm)          # терпимость к несовпадению
        for f in others:
            flow = self._flow(cur, f)
            if float(np.abs(flow).max()) < 0.08:      # неподвижный кадр — без пересчёта пикселей
                wy, wc, wh_ = f.y, f.c, f.yh
            else:
                # почти нулевое движение считаем нулевым: статичные места остаются резкими
                mag = cv2.magnitude(cv2.extractChannel(flow, 0), cv2.extractChannel(flow, 1))
                k = np.clip((mag - 0.06) * 12.0, 0, 1)
                flow = cv2.multiply(flow, cv2.merge([k, k]))
                mx, my = self._maps(flow, (h, w))
                wy = cv2.remap(f.y, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                mx, my = self._maps(flow, (hh, wh))
                wc = cv2.remap(f.c, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                wh_ = cv2.resize(wy, (wh, hh), interpolation=cv2.INTER_AREA)
            d = cv2.subtract(cur.yh, wh_)
            e = cv2.multiply(cv2.blur(cv2.multiply(d, d), (5, 5)), inv)
            m = cv2.blur(d, (9, 9))                   # сдвиг средней яркости: тени, медленное движение
            e = cv2.add(e, cv2.multiply(cv2.multiply(m, m), inv * 6.0))
            dc = cv2.subtract(ccur, wc)
            dc = cv2.blur(cv2.multiply(dc, dc), (5, 5))
            e = cv2.add(e, cv2.multiply((dc[..., 0] + dc[..., 1]) * 0.5, invc))
            wt = cv2.exp(cv2.max(e - 2.6, 0) * (-1.0 / (hs * 1.6)))
            warped.append((wy, wc, wt))
        if s["dust"] and len(warped) >= 2:
            ycur, ccur = self._dust(cur, warped)
        amount = max(st, cm * 0.8)
        num, den = ycur.copy(), None
        cn = ccur.copy()
        wsum = np.zeros((hh, wh), np.float32)
        wsq = np.zeros((hh, wh), np.float32)
        for wy, wc, wt in warped:
            wt = wt * min(1.0, 0.25 + amount)
            wsum += wt
            cv2.accumulateSquare(wt, wsq)
            wf = cv2.resize(wt, (w, h), interpolation=cv2.INTER_LINEAR)
            cv2.accumulateProduct(wf, wy, num)
            cv2.accumulateProduct(cv2.merge([wt, wt]), wc, cn)
        den = cv2.resize(wsum, (w, h), interpolation=cv2.INTER_LINEAR) + 1.0
        yt = cv2.divide(num, den)
        ct = cv2.divide(cn, cv2.merge([wsum + 1.0, wsum + 1.0]))
        # во сколько раз упал шум: для пространственного фильтра
        left = cv2.sqrt(cv2.divide(wsq + 1.0, cv2.pow(wsum + 1.0, 2.0)))
        return yt, ct, left

    def _dust(self, cur, warped):
        """Точка есть только в одном кадре, а соседи между собой совпадают — это пыль или сбой."""
        (a, ca, _), (b, cb, _) = warped[0], warped[1]
        lo, hi = cv2.min(a, b), cv2.max(a, b)
        thr = 8.0 + 3.0 * float(np.sqrt((np.array(self.p["y"]) ** 2).sum()))
        out = cv2.max(cv2.subtract(cur.y, hi), cv2.subtract(lo, cur.y))
        agree = cv2.blur(cv2.absdiff(a, b), (5, 5)) < thr * 0.6
        m = ((out > thr) & agree).astype(np.uint8)
        # крупные пятна — это движение, а не пыль
        big = cv2.blur(m.astype(np.float32), (41, 41)) > 0.30
        m[big] = 0
        if m.any():
            mf = cv2.GaussianBlur(cv2.dilate(m, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 0.8)
            mf = np.minimum(mf * 1.5, 1)
            y = cur.y + ((a + b) * 0.5 - cur.y) * mf
            mh = cv2.resize(mf, (cur.c.shape[1], cur.c.shape[0]), interpolation=cv2.INTER_AREA)
            c = cur.c + ((ca + cb) * 0.5 - cur.c) * np.minimum(mh * 1.5, 1)[..., None]
            return y, c
        return cur.y, cur.c

    def _hot(self, y):
        """Горящие пиксели матрицы: одиночная точка намного ярче всех соседей, стоит на месте во всех кадрах."""
        thr = 11.0 + 4.0 * float(np.sqrt((np.array(self.p["y"]) ** 2).sum()))
        med = cv2.medianBlur(y, 5)
        d = cv2.subtract(y, med)
        hot = ((d > thr) & (d > cv2.blur(cv2.absdiff(y, med), (9, 9)) * 7.0)).astype(np.uint8)
        if not hot.any():
            return y
        hf = cv2.GaussianBlur(cv2.dilate(hot, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 0.6)
        return y + (med - y) * np.minimum(hf * 1.8, 1)

    # ---------- пространство
    def _shrink(self, b, sig, k):
        """Подавление шума в полосе: сначала грубая оценка, потом уточнение по ней (Винер)."""
        n2 = cv2.multiply(sig, sig)
        v = cv2.blur(cv2.multiply(b, b), (5, 5))
        g = cv2.max(cv2.subtract(1.0, cv2.divide(n2 * (1.15 * k), v + 1e-4)), 0)
        p = cv2.multiply(b, g)
        v = cv2.blur(cv2.multiply(p, p), (3, 3)) * 1.2
        return cv2.multiply(b, cv2.divide(v, v + n2 * (0.6 * k) + 1e-4))

    def _spatial(self, y, c, left, nz):
        s = self.s
        st = s["spatial"]
        gr = s["grain"]
        gw = [gr[0], gr[1], (gr[1] + gr[2]) / 2, gr[2]]
        kbase = (0.35 + 3.4 * st * st + 0.9 * st) if st > 0.01 else 0.0
        by, gy = _bands(y, LEVELS)
        h, w = y.shape
        if kbase > 0 and s["luma"] > 0.01:
            for i, b in enumerate(by):
                q = self.p["y"][i] * s["luma"]
                k = kbase * gw[i]
                if q * k < 0.02:
                    continue
                m = cv2.resize(cv2.multiply(nz, left), (b.shape[1], b.shape[0]), interpolation=cv2.INTER_LINEAR)
                by[i] = self._shrink(b, m * q, k)
        if s["sharpen_on"]:
            a = s["sharpen"]
            for i, amt in ((0, 1.7 * a), (1, 0.9 * a), (2, 0.25 * a)):
                if i < len(by):
                    b = by[i]
                    lim = 16.0                         # крупные перепады не усиливаем — без ореолов
                    by[i] = cv2.add(b, cv2.divide(b * amt, 1.0 + cv2.pow(b * (1 / lim), 2.0)))
        yo = _rebuild(by, gy)
        if kbase > 0 and s["chroma"] > 0.01:
            bc, gc = _bands(c, CLEVELS)
            for i, b in enumerate(bc):
                q = self.p["c"][i] * s["chroma"] * 1.15
                if q < 0.02:
                    continue
                m = cv2.resize(cv2.multiply(nz, left), (b.shape[1], b.shape[0]), interpolation=cv2.INTER_LINEAR) * q
                bc[i] = cv2.merge([self._shrink(b[..., 0].copy(), m, kbase * 1.6), self._shrink(b[..., 1].copy(), m, kbase * 1.6)])
            c = _rebuild(bc, gc)
        return yo, c

    # ---------- сжатие
    def _decompress(self, y, c):
        a = self.s["compress"]
        # рябь вокруг контуров и квадраты: сглаживание, которое не переходит через границы
        rng = 5.0 + 15.0 * a
        f = cv2.bilateralFilter(y, 7, rng, 2.4)
        # сильнее — рядом с контурами (там «комары») и на ровном, слабее — на настоящей фактуре
        gx, gy = cv2.Sobel(f, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(f, cv2.CV_32F, 0, 1, ksize=3)
        edge = cv2.magnitude(gx, gy) * 0.25
        near = cv2.blur(cv2.dilate(edge, np.ones((9, 9), np.uint8)), (9, 9))
        near = np.clip((near - 10.0) / 25.0, 0, 1)
        r = cv2.subtract(y, f)
        act = cv2.sqrt(cv2.blur(cv2.multiply(r, r), (9, 9)))
        tex = np.clip((act - 1.2) / 2.5, 0, 1) * (1.0 - near)
        k = a * (0.95 - 0.65 * tex)
        y = y - r * k
        # ступеньки на градиентах
        for rad, thr in ((9, 1.2 + 1.8 * a), (25, 0.8 + 1.4 * a)):
            b = cv2.blur(y, (rad, rad))
            d = cv2.subtract(b, y)
            flat = cv2.blur(cv2.absdiff(y, b), (rad, rad))
            m = np.clip(1.6 - cv2.max(cv2.absdiff(b, y) * (1 / thr), flat * (1.6 / thr)), 0, 1)
            y = y + d * m * min(1.0, a * 1.3)
        c = np.dstack([c[..., i] + (cv2.bilateralFilter(c[..., i].copy(), 7, 4.0 + 8.0 * a, 2.5) - c[..., i]) * min(1.0, a * 1.3)
                       for i in (0, 1)])
        return y, c

    # ---------- кадр
    def _center(self):
        win = list(self.buf)
        ci = self.center
        cur = win[ci]
        s = self.s
        y, c = cur.y, cur.c
        nz = self._noise_at(cur.yh)
        left = np.ones(cur.yh.shape, np.float32)
        if self.R:
            others = []
            for k in range(1, self.R + 1):            # ближние кадры первыми, для фильтра пыли — оба соседа
                for j in (ci - k, ci + k):
                    if 0 <= j < len(win):
                        others.append(win[j])
            if others:
                y, c, left = self._temporal(cur, others)
        if s["denoise"] or s["sharpen_on"]:
            if s["denoise"]:
                y, c = self._spatial(y, c, left, nz)
            else:
                keep = s["spatial"]
                s["spatial"] = 0.0
                y, c = self._spatial(y, c, left, nz)
                s["spatial"] = keep
        dith = None
        if s["compress"] > 0.001:
            y, c = self._decompress(y, c)
        if s["neural"] > 0.001:
            y = self._neural(cur.img, y, c, cur.c)
        if cur.img.dtype == np.uint8:
            if self._dither is None or self._dither.shape[0] < y.shape[0] or self._dither.shape[1] < y.shape[1]:
                rs = np.random.RandomState(7)
                self._dither = (rs.random_sample(y.shape) + rs.random_sample(y.shape) - 1.0).astype(np.float32) * 0.5
            dith = self._dither
        out = _join(cur.img, y, c - cur.c, dith, self.out16, cur.c,
                    self.p["c"][0] * s["chroma"] if s["denoise"] and s["spatial"] > 0.01 else 0.0)
        return cur.idx, cur.img, out, cur.extra

    def _neural(self, img, y, c, c0):
        from . import neural
        if self._net is None:
            self._net = neural.get()
        base = _join(img, y, c - c0)
        r = self._net.run(base)
        ry = cv2.cvtColor(r * (1 / 255.0), cv2.COLOR_BGR2YCrCb)[..., 0] * 255.0
        return y + (ry - y) * self.s["neural"]

    # ---------- поток
    def push(self, img, extra=None):
        self.buf.append(self._prep(self.n, img, extra))
        self.n += 1
        return self._drain(self.R)

    def flush(self):
        return self._drain(0)

    def _drain(self, ahead):
        res = []
        while self.center < len(self.buf) and len(self.buf) - 1 - self.center >= ahead:
            res.append(self._center())
            self.center += 1
            if self.center > self.R:
                self.buf.popleft()
                self.center -= 1
        return res

    def one(self, frames, k):
        """Один кадр k из списка (для превью)."""
        lo, hi = max(0, k - self.R), min(len(frames), k + self.R + 1)
        self.buf = deque(self._prep(i, frames[i], None) for i in range(lo, hi))
        self.center = k - lo
        r = self._center()
        self.buf.clear()
        self.center = 0
        return r[2]
