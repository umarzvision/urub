# -*- coding: utf-8 -*-
"""Проверка движка uRub:  python tests/test_engine.py"""
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("URUB_CONFIG", tempfile.mkdtemp())
from jilo import core, enhance  # noqa: E402

W, H = 640, 360
D = tempfile.mkdtemp()


def scene(n, move=2.0):
    """Гладкий фон, фактура и едущий предмет."""
    rs = np.random.RandomState(3)
    tex = cv2.GaussianBlur(rs.randint(0, 255, (H, W + 200, 3), np.uint8), (0, 0), 3)
    tex = cv2.convertScaleAbs(tex, alpha=0.9, beta=-60)
    out = []
    for i in range(n):
        g = np.tile(np.linspace(40, 90, W, dtype=np.float32)[None, :, None], (H, 1, 3)).astype(np.uint8)
        x = int(i * move)
        g[180:330] = tex[180:330, x:x + W]
        cv2.rectangle(g, (60 + 3 * i, 40), (180 + 3 * i, 130), (60, 140, 200), -1)
        cv2.putText(g, "uRub", (75 + 3 * i, 100), 0, 1, (240, 240, 240), 2, cv2.LINE_AA)
        out.append(g)
    return out


def noisy(fr, s=7):
    rs = np.random.RandomState(5)
    return [np.clip(f + cv2.GaussianBlur(rs.randn(H, W, 3), (0, 0), 0.7) * s * 1.7, 0, 255).astype(np.uint8) for f in fr]


def run(fr, settings, **kw):
    s = core.settings_from(dict({"bands": False}, **settings))
    c = core.Chain(s, enhance.measure_profile(fr[::4]), **kw)
    out = []
    for f in fr:
        out += c.push(f)
    out += c.flush()
    assert [o[0] for o in out] == list(range(len(fr))), "порядок кадров"
    return [o[2] for o in out]


def psnr(a, b):
    return float(np.mean([cv2.PSNR(x, y) for x, y in zip(a, b)]))


def test_noise():
    ref = scene(12)
    src = noisy(ref)
    a, b = psnr(src, ref), psnr(run(src, {"denoise": True}), ref)
    print("  шум: %.1f -> %.1f дБ" % (a, b))
    assert b > a + 5
    b16 = run([f.astype(np.uint16) * 257 for f in src], {"denoise": True})
    assert b16[0].dtype == np.uint16
    assert psnr([(f / 257).round().astype(np.uint8) for f in b16], ref) > a + 5
    assert run(src, {"denoise": True}, out16=True)[0].dtype == np.uint16


def test_clean_untouched():
    ref = scene(9)
    v = psnr(run(ref, {"denoise": True}), ref)
    print("  чистое видео почти не меняется: %.1f дБ" % v)
    assert v > 38


def test_dust():
    ref = scene(9, 0)
    src = [f.copy() for f in ref]
    rs = np.random.RandomState(1)
    pts = [(int(rs.randint(200, W - 20)), int(rs.randint(140, 175))) for _ in range(6)]
    for x, y in pts:
        cv2.circle(src[4], (x, y), 2, (255, 255, 255), -1)
    for f in src:
        f[20, 500] = 255                      # горящий пиксель на всех кадрах
    o = run(src, {"dust": True})[4]
    d = [abs(int(o[y, x].mean()) - int(ref[4][y, x].mean())) for x, y in pts + [(500, 20)]]
    print("  точки: остаток", d)
    assert max(d) < 25


def test_bands():
    out = []
    for i in range(24):
        g = np.full((H, W, 3), 60, np.uint8)
        g[:, 100:] = (200, 90, 40)
        k = 1 - 0.35 * np.exp(-((np.arange(H) - (i * 23) % H) / 25.0) ** 2)
        g[:, 100:] = (g[:, 100:] * k[:, None, None]).astype(np.uint8)
        out.append(g)
    r = run(out, {"bands": True, "strength": 1.0})
    sp = lambda f: float(np.ptp(f[:, 400, 0].astype(int)))
    print("  полосы экрана: перепад %d -> %d" % (sp(out[12]), sp(r[12])))
    assert sp(r[12]) < 0.3 * sp(out[12])


def ff(*a):
    subprocess.run([core.get_ffmpeg(), "-y", "-loglevel", "error"] + list(a), check=True)


def test_files():
    src = os.path.join(D, "исходник 1.mov")
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30000/1001:d=2", "-f", "lavfi", "-i", "sine=d=2", "-vf",
       "scale=out_color_matrix=bt709,format=yuv420p", "-c:v", "libx264", "-crf", "6", "-colorspace", "bt709",
       "-color_primaries", "bt709", "-color_trc", "bt709", "-timecode", "01:00:00:00", src)
    i = core.probe(src)
    assert (i["w"], i["h"], i["fps_num"], i["fps_den"], i["frames"], i["tc"]) == (1280, 720, 30000, 1001, 60, "01:00:00:00"), i
    a = core.read_frames(src, 20, 1, i)[0]
    for fmt, ext in (("mp4", ".mp4"), ("prores", ".mov"), ("prores_lt", ".mov")):
        out = os.path.join(D, fmt + ext)
        r = core.process_file(src, out, {"bands": False}, fmt)
        j = core.probe(out)
        b = core.read_frames(out, 20, 1, j)[0]
        shift = np.abs((b.astype(float) - a).mean((0, 1))).max()
        assert r["ok"] and r["frames"] == 60 and j["audio"] and j["tc"] == i["tc"], (r, j)
        assert shift < 1.0 and cv2.PSNR(a, b) > 33, (fmt, shift, cv2.PSNR(a, b))
    # клип Premiere на 50 % скорости в секвенции 25 к/с: те же кадры, что показывает таймлайн
    T = core.TICKS
    clip = dict(in_ticks=str(T // 2), out_ticks=str(T), timeline_ticks=str(T), seq_frame_ticks=str(T // 25), speed=0.5)
    pos, _ = core.clip_positions(clip, i)
    out = os.path.join(D, "clip.mov")
    r = core.process_file(src, out, {"bands": False, "denoise": True}, "prores", clip=clip)
    j = core.probe(out)
    assert r["frames"] == 25 == j["frames"] and j["fps"] == 25
    for k in (0, 7, 24):
        b = core.read_frames(out, k, 1, j)[0]
        near = [cv2.PSNR(core.read_frames(src, q, 1, i)[0], b) for q in (pos[k] - 1, pos[k], pos[k] + 1)]
        assert near[1] == max(near) and near[1] > 33, near
    try:
        core.clip_positions(dict(clip, reversed=True), i)
        assert False
    except core.ProcessError:
        pass
    # отмена не оставляет мусора
    r = core.process_file(src, os.path.join(D, "x.mp4"), {"bands": False}, "mp4", cancel=lambda: True)
    assert r.get("cancelled") and not [f for f in os.listdir(D) if f.startswith("x.")]
    print("  файлы, цвет, звук, таймкод, клип таймлайна: ok")


def test_disk_space():
    src = os.path.join(D, "g.mp4")
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=50:d=2", "-f", "lavfi", "-i", "sine=d=2", "-vf",
       "scale=out_range=pc:out_color_matrix=bt709,format=yuvj420p", "-c:v", "libx264", "-color_range", "pc", "-colorspace", "bt709", src)
    r = core.process_file(src, os.path.join(D, "g_out.mp4"), {"bands": False}, "mp4")
    a, b = (core.read_frames(f, 30, 1, core.probe(f))[0] for f in (src, r["out"]))
    j = core.probe(r["out"])
    assert j["audio"] and abs(j["duration"] - 2) < 0.1 and np.abs((b.astype(float) - a).mean((0, 1))).max() < 1.2
    real, core.shutil.disk_usage = core.shutil.disk_usage, lambda p: type("U", (), {"free": 1000})
    try:
        core.process_file(src, os.path.join(D, "no.mov"), {"bands": False}, "prores")
        assert False
    except core.ProcessError as e:
        assert "места" in str(e)
    finally:
        core.shutil.disk_usage = real
    print("  полный диапазон (GoPro), звук, место на диске: ok")


def test_analyze():
    p = os.path.join(D, "low.mp4")
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=2", "-c:v", "libx264", "-b:v", "250k", "-pix_fmt", "yuv420p", p)
    r = core.analyze(p, core.probe(p))
    print("  автоподбор: сжатие", r["compression"], "шум", r["noise"])
    assert r["settings"]["compress"] > 0.3


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            print(n)
            f()
    print("Все проверки пройдены")
