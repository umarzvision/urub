# -*- coding: utf-8 -*-
"""uRub — локальный сервер интерфейса (127.0.0.1)."""
import base64
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

import cv2
import numpy as np

from . import core, enhance, neural, panel, paths
from .updater import UPDATER

VERSION = paths.VERSION


UI_DIR = os.path.join(paths.resource_dir(), "ui")
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2", ".otf": "font/otf", ".ttf": "font/ttf"}


def _jpeg(img, width=None, q=88):
    if width and img.shape[1] > width:
        h = int(round(img.shape[0] * width / img.shape[1]))
        img = cv2.resize(img, (width, h), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return buf.tobytes()


def _data_url(img, width=None, q=88):
    return "data:image/jpeg;base64," + base64.b64encode(_jpeg(img, width, q)).decode("ascii")


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    return o


def reveal(path):
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
        return True
    except Exception:
        return False


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.path = None
        self.info = None
        self.cache = {}            # (s0, count) -> frames
        self.analysis = {}         # ключ анализа -> подготовленные кадры
        self.last_orig = None      # последний исходный кадр превью (для пипетки)
        self.profile = None        # профиль шума, снятый автоматически
        self.auto = {}             # кусок видео -> результат автоподбора
        self.motion = {"state": "idle"}
        self.motion_frames = ([], [])
        self.export = {"state": "idle"}
        self.cancel_export = False
        self.cancel_motion = False

    # --------------------------------------------------- файл
    def load(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip().strip('"').strip("'")))
        if not os.path.isfile(path):
            raise ValueError("Файл не найден: " + path)
        info = core.probe(path)
        with self.lock:
            self.path = path
            self.info = info
            self.cache = {}
            self.analysis = {}
            self.last_orig = None
            self.profile = None
            self.auto = {}
            self.motion = {"state": "idle"}
            self.motion_frames = ([], [])
        return {"path": path, "name": os.path.basename(path), "dir": os.path.dirname(path),
                "size_mb": round(os.path.getsize(path) / 1048576, 1), **info}

    def need(self):
        if not self.path:
            raise ValueError("Сначала откройте видео")

    def _frames(self, s0, count):
        key = (s0, count)
        fr = self.cache.get(key)
        if fr is None:
            fr = core.read_frames(self.path, s0, count, self.info)
            if len(self.cache) > 2:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = fr
        return fr

    def frame_no(self, t):
        return min(max(int(float(t) * self.info["fps"] + 0.5), 0), max(self.info["frames"], 1) - 1)

    # --------------------------------------------------- автоподбор и профиль шума
    def analyze(self, t0=None, t1=None):
        self.need()
        lo = 0 if t0 is None else self.frame_no(t0)
        hi = None if t1 is None else self.frame_no(t1)
        with self.lock:
            if (lo, hi) not in self.auto:
                self.auto[(lo, hi)] = core.analyze(self.path, self.info, lo, hi)
            r = self.auto[(lo, hi)]
            self.profile = r["profile"]
        return r

    def measure(self, t, region):
        """Профиль по выделенному ровному участку текущего кадра и соседних."""
        self.need()
        region = core.settings_from({"noise_region": region})["noise_region"]
        if not region:
            raise ValueError("Участок слишком маленький")
        fi = self.frame_no(t)
        with self.lock:
            fr = self._frames(max(0, fi - 1), 3)
            if not fr:
                raise ValueError("Не удалось прочитать кадр")
            p = enhance.measure_profile(fr, region)
        if self.profile and self.profile["level"] > 0.5:      # как шум зависит от яркости — из автоматического профиля
            q = np.interp(p["mean"], enhance.CURVE_X, self.profile["curve"])
            p["curve"] = [round(float(c / q), 3) for c in self.profile["curve"]]
        p["noise"] = enhance.noise_label(p["level"])
        return p

    def _profile(self, s):
        if (s["denoise"] or s["compress"] > 0 or s["dust"]) and not s["profile"] and self.profile is None:
            self.profile = enhance.measure_profile(core.sample_frames(self.path, self.info, 5))
        return s["profile"] or self.profile

    # --------------------------------------------------- превью кадра
    def preview(self, t, settings, width=1600, noise=False):
        self.need()
        fps = self.info["fps"]
        fi = self.frame_no(t)
        st_ = core.settings_from(settings)
        with self.lock:
            chain = core.Chain(st_, self._profile(st_))
            R = chain.e.delay if chain.e else 0
            wide = 2 * core.WIN if chain.p else 0
            s0 = max(0, fi - R - wide)
            count = fi - s0 + R + (core.WIN if chain.p else 0) + 1
            frames = self._frames(s0, count)
            if not frames:
                raise ValueError("Не удалось прочитать кадр")
            want = min(fi - s0, len(frames) - 1)
            a = b = frames[want]
            st = {"active": False, "frac": 0.0, "gain_max": 1.0, "flicker": 1.0}
            lo, hi = max(0, want - R), min(len(frames), want + R + 1)
            near = frames[lo:hi]
            if chain.p:
                akey = (s0, count, json.dumps([st_["color"], st_["region"], st_["direction"], st_["bands"]]))
                prepared = self.analysis.get(akey)
                if prepared is None:
                    prepared = chain.p.analyze_list(frames)
                    self.analysis = {akey: prepared}      # храним только последний анализ
                done = [chain.p.render_index(prepared, k) for k in range(lo, hi)]
                near = [d[2] for d in done]
                b, st = near[want - lo], done[want - lo][3]
            if chain.e:
                b = chain.e.one(near, want - lo)
            self.last_orig = a
        r = {"t": (s0 + want) / fps, "frame": s0 + want, "before": _data_url(a, width), "after": _data_url(b, width),
             "stats": st, "enhanced": chain.e is not None}
        if noise:      # «Шум»: что именно убрано, усилено в 5 раз
            r["noise"] = _data_url(cv2.addWeighted(a, 5, b, -5, 128), width)
        return r

    def sample(self, x, y):
        if self.last_orig is None:
            raise ValueError("Нет кадра")
        return core.sample_color(self.last_orig, float(x), float(y))

    # --------------------------------------------------- просмотр в движении
    def motion_start(self, t, seconds, settings):
        self.need()
        if self.motion.get("state") == "running":
            self.cancel_motion = True
            for _ in range(100):
                if self.motion.get("state") != "running":
                    break
                time.sleep(0.05)
        self.cancel_motion = False
        n = int(round(float(seconds) * self.info["fps"]))
        fi = self.frame_no(t)
        self.motion = {"state": "running", "done": 0, "total": n, "fps": self.info["fps"], "t": fi / self.info["fps"]}
        self.motion_frames = ([], [])
        threading.Thread(target=self._motion_job, args=(self.path, dict(self.info), fi, n, settings), daemon=True).start()
        return self.motion

    def _motion_job(self, path, info, fi, n, settings):
        dec = None
        try:
            s = core.settings_from(settings)
            with self.lock:
                p = core.Chain(s, self._profile(s))
            s0 = max(0, fi - p.lead)
            dec = core.open_decoder(path, info, s0, (fi - s0) + n + p.lead)
            A, B = [], []

            def take(items):
                for i, a, b, _ in items:
                    if fi <= s0 + i < fi + n:
                        A.append(_jpeg(a, 1280, 84)); B.append(_jpeg(b, 1280, 84))
                        self.motion["done"] = len(A)
            for f in core.iter_frames(dec, info):
                if self.cancel_motion:
                    self.motion = {"state": "idle"}
                    return
                take(p.push(f))
            take(p.flush())
            self.motion_frames = (A, B)
            self.motion = {"state": "done", "done": len(A), "total": len(A), "fps": info["fps"], "n": len(A)}
        except Exception as e:
            traceback.print_exc()
            self.motion = {"state": "error", "error": str(e)}
        finally:
            if dec:
                dec.kill()

    # --------------------------------------------------- экспорт
    def export_start(self, settings, fmt="mp4", out=None, clip=None, path=None):
        """Весь файл или клип таймлайна Premiere (clip). path — если файл не тот, что открыт."""
        path = path or self.path
        if not path:
            raise ValueError("Сначала откройте видео")
        if not os.path.isfile(path):
            raise ValueError("Файл не найден: " + path)
        with self.lock:
            if self.export.get("state") == "running":
                raise ValueError("Обработка уже идёт")
            out = out or core.output_name(path, settings, fmt)
            if os.path.exists(out) and os.path.samefile(out, path):
                raise ValueError("Нельзя записать результат поверх исходника")
            self.cancel_export = False
            self.export = {"state": "running", "done": 0, "total": self.info["frames"] if self.info and path == self.path else 0,
                           "speed": 0, "eta": None, "out": out, "started": time.time()}
        prof = self.profile if path == self.path else None
        threading.Thread(target=self._export_job, args=(path, dict(settings or {}), fmt, out, clip, prof), daemon=True).start()
        return self.export

    def _export_job(self, path, settings, fmt, out, clip, prof):
        def prog(done, total, speed):
            eta = (total - done) / speed if speed > 0 and total else None
            self.export.update({"done": done, "total": total, "speed": round(speed, 1), "eta": eta})
        try:
            r = core.process_file(path, out, settings, fmt=fmt, clip=clip, progress=prog, cancel=lambda: self.cancel_export, profile=prof)
            if r.get("ok"):
                self.export.update({"state": "done", "out": r["out"], "seconds": r["seconds"], "frames": r["frames"]})
            elif r.get("cancelled"):
                self.export = {"state": "cancelled"}
            else:
                self.export = {"state": "error", "error": r.get("error", "Ошибка")}
        except Exception as e:
            traceback.print_exc()
            self.export = {"state": "error", "error": str(e)}


def neural_status():
    n = neural._net
    return {"available": neural.available(), "device": n.device if n else None}


ON_QUIT = []          # app.py кладёт сюда закрытие окна — нужно для установки обновления


def install_update(relaunch=True):
    if STATE.export.get("state") == "running":
        raise ValueError("Идёт обработка видео. Обновление поставится после неё.")
    UPDATER.install(relaunch)

    def bye():
        time.sleep(0.6)
        for f in ON_QUIT:
            try:
                f()
            except Exception:
                pass
        time.sleep(1.5)
        os._exit(0)
    threading.Thread(target=bye, daemon=True).start()
    return {"ok": True}


STATE = State()


class Handler(BaseHTTPRequestHandler):
    server_version = "uRub/" + VERSION

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(_clean(body), ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    def _allowed(self):
        """Сервер только для своего окна и панели Premiere: чужие сайты в браузере не пускаем."""
        port = self.server.server_address[1]
        own = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in own and (origin is None or origin in {"http://" + h for h in own})

    def do_GET(self):
        u = urlparse(self.path)
        if not self._allowed():
            return self._send(403, {"error": "нет доступа"})
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._static("index.html")
            if u.path.startswith("/ui/"):
                return self._static(unquote(u.path[4:]))
            if u.path == "/api/defaults":
                return self._send(200, {"defaults": core.DEFAULTS, "presets": core.PRESETS, "version": VERSION,
                                        "platform": sys.platform, "neural": neural_status(),
                                        "prefs": paths.read_json("prefs.json", {}), "profiles": paths.read_json("profiles.json", {})})
            if u.path == "/api/update":
                return self._send(200, UPDATER.status())
            if u.path == "/api/panel":
                return self._send(200, panel.status())
            if u.path == "/api/motion_status":
                return self._send(200, STATE.motion)
            if u.path == "/api/motion_frame":
                side = q.get("side", ["b"])[0]
                i = int(q.get("i", ["0"])[0])
                arr = STATE.motion_frames[0 if side == "a" else 1]
                if 0 <= i < len(arr):
                    return self._send(200, arr[i], "image/jpeg")
                return self._send(404, {"error": "нет кадра"})
            if u.path == "/api/export_status":
                return self._send(200, STATE.export)
            return self._send(404, {"error": "not found"})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        if not self._allowed():
            return self._send(403, {"error": "нет доступа"})
        try:
            d = self._json()
            if u.path == "/api/load":
                return self._send(200, STATE.load(d.get("path", "")))
            if u.path == "/api/preview":
                return self._send(200, STATE.preview(d.get("t", 0), d.get("settings"), int(d.get("width", 1600)), bool(d.get("noise"))))
            if u.path == "/api/analyze":
                return self._send(200, STATE.analyze(d.get("t0"), d.get("t1")))
            if u.path == "/api/profile":
                return self._send(200, STATE.measure(d.get("t", 0), d.get("region")))
            if u.path == "/api/profiles":          # сохранённые профили камер
                a = paths.read_json("profiles.json", {})
                name = str(d.get("name") or "").strip()[:60]
                if name and d.get("profile"):
                    a[name] = d["profile"]
                elif name:
                    a.pop(name, None)
                paths.write_json("profiles.json", a)
                return self._send(200, a)
            if u.path == "/api/prefs":
                a = paths.read_json("prefs.json", {})
                a.update({k: v for k, v in d.items() if isinstance(k, str)})
                paths.write_json("prefs.json", a)
                return self._send(200, {"ok": True})
            if u.path == "/api/neural":            # включить нейросеть заранее и узнать, на чём она считает
                return self._send(200, {"available": True, "device": neural.get().device})
            if u.path == "/api/update_check":
                UPDATER.start(d.get("download"))
                return self._send(200, UPDATER.status())
            if u.path == "/api/update_install":
                return self._send(200, install_update())
            if u.path == "/api/panel_install":
                a = paths.read_json("prefs.json", {})
                a["panel_removed"] = bool(d.get("remove"))
                paths.write_json("prefs.json", a)
                panel.remove() if d.get("remove") else panel.install()
                return self._send(200, panel.status())
            if u.path == "/api/sample":
                return self._send(200, STATE.sample(d.get("x", 0.5), d.get("y", 0.5)))
            if u.path == "/api/motion":
                return self._send(200, STATE.motion_start(d.get("t", 0), d.get("seconds", 2), d.get("settings")))
            if u.path == "/api/motion_cancel":
                STATE.cancel_motion = True
                return self._send(200, {"ok": True})
            if u.path == "/api/export":
                return self._send(200, STATE.export_start(d.get("settings"), d.get("fmt", "mp4"), d.get("out"), d.get("clip"), d.get("path")))
            if u.path == "/api/cancel":
                STATE.cancel_export = True
                return self._send(200, {"ok": True})
            if u.path == "/api/out_name":
                if not STATE.path:
                    return self._send(200, {"out": ""})
                return self._send(200, {"out": core.output_name(STATE.path, d.get("settings"), d.get("fmt", "mp4"))})
            if u.path == "/api/reveal":
                return self._send(200, {"ok": reveal(d.get("path") or STATE.path or "")})
            return self._send(404, {"error": "not found"})
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e)})

    def _static(self, rel):
        p = os.path.normpath(os.path.join(UI_DIR, rel))
        if not p.startswith(os.path.normpath(UI_DIR)) or not os.path.isfile(p):
            return self._send(404, {"error": "not found"})
        with open(p, "rb") as f:
            data = f.read()
        return self._send(200, data, MIME.get(os.path.splitext(p)[1].lower(), "application/octet-stream"))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start(port=None):
    port = port or free_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, "http://127.0.0.1:%d/" % port
