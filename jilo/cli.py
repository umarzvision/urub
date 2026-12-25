# -*- coding: utf-8 -*-
"""uRub — запуск без окна: движок для панели Premiere и служебные команды.

  --serve                     локальный сервер для панели; печатает @@URUB {"url": …}, живёт, пока открыт stdin
  --install-panel [--if-needed] / --remove-panel
  --check                     проверка сборки (JSON)
  --version
"""
import json
import os
import sys
import threading

from . import paths


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass
    cmd = sys.argv[1]
    if cmd == "--version":
        print(paths.VERSION)
        return 0
    from . import panel
    if cmd == "--install-panel":
        if "--if-needed" in sys.argv:
            s = panel.status()
            if not (s["premiere"] or s["installed"]) or paths.read_json("prefs.json", {}).get("panel_removed"):
                print("Premiere Pro не найден — панель не нужна")
                return 0
        print(panel.install())
        return 0
    if cmd == "--remove-panel":
        panel.remove()
        return 0
    if cmd == "--check":
        return check()
    return serve()


def serve():
    from . import server
    from .updater import UPDATER
    _, url = server.start()
    print("@@URUB " + json.dumps({"url": url, "version": paths.VERSION}), flush=True)
    if UPDATER.auto():
        threading.Timer(5, UPDATER.start).start()
    try:                       # Premiere закрылся — закрываемся и мы
        while sys.stdin.buffer.read(1):
            pass
    except Exception:
        pass
    server.STATE.cancel_export = True
    if server.STATE.export.get("state") == "running":
        import time
        for _ in range(50):
            if server.STATE.export.get("state") != "running":
                break
            time.sleep(0.1)
    os._exit(0)


def check():
    """Прогнать движок на маленьком ролике: ffmpeg, фильтры, нейросеть, запись."""
    import shutil
    import tempfile
    from . import core, neural
    r = {"version": paths.VERSION, "ok": False}
    d = tempfile.mkdtemp()
    try:
        src = os.path.join(d, "a.mp4")
        core._run([core.get_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=1",
                   "-f", "lavfi", "-i", "sine=d=1", "-vf", "noise=alls=20:allf=t", "-c:v", "libx264", "-pix_fmt", "yuv420p", src], check=True)
        r["probe"] = {k: core.probe(src)[k] for k in ("w", "h", "fps", "frames")}
        s = {"bands": False, "denoise": True, "compress": 0.5}
        for fmt, ext in (("mp4", ".mp4"), ("prores", ".mov")):
            q = core.process_file(src, os.path.join(d, "o" + ext), s, fmt)
            r[fmt] = q.get("frames") or q
        r["neural"] = False
        if neural.available():
            import numpy as np
            n = neural.get()
            r["neural"] = n.run(np.zeros((360, 640, 3), np.uint8)).shape == (360, 640, 3)
            r["device"] = n.device
        r["ok"] = r["mp4"] == 25 and r["prores"] == 25 and r["neural"] is True
    except Exception as e:
        r["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["ok"] else 1
