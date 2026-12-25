# -*- coding: utf-8 -*-
"""uRub — автообновление из релизов GitHub (программа и панель Premiere обновляются вместе)."""
import hashlib
import json
import os
import platform
import ssl
import subprocess
import sys
import threading
import urllib.request

from . import paths

API = "https://api.github.com/repos/%s/releases/latest" % paths.REPO
PAGE = "https://github.com/%s/releases/latest" % paths.REPO


def _vt(v):
    return tuple(int("".join(c for c in x if c.isdigit()) or 0) for x in str(v).lstrip("v").split("."))


def _open(url, timeout=30):
    if not url.startswith("https://"):
        raise ValueError("Небезопасный адрес обновления")
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    rq = urllib.request.Request(url, headers={"User-Agent": "uRub/" + paths.VERSION, "Accept": "*/*"})
    return urllib.request.urlopen(rq, timeout=timeout, context=ctx)


def _asset(assets):
    if sys.platform.startswith("win"):
        ok = [a for a in assets if a["name"].startswith("uRub-Setup-") and a["name"].endswith(".exe")]
    elif sys.platform == "darwin":
        arch = "AppleSilicon" if platform.machine() == "arm64" else "Intel"
        ok = [a for a in assets if a["name"].endswith("%s.dmg" % arch)]
    else:
        ok = []
    return ok[0] if ok else None


def _bundle():
    """Путь к uRub.app, внутри которого мы работаем (Mac)."""
    p = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(sys.executable))))
    return p if p.endswith(".app") else None


def can_install():
    """'' — можно обновиться самим, иначе причина."""
    if not getattr(sys, "frozen", False):
        return "Программа запущена из исходников"
    if sys.platform.startswith("win"):
        return "" if os.path.isfile(os.path.join(os.path.dirname(sys.executable), "unins000.exe")) else \
            "Это версия без установки. Скачайте установщик."
    b = _bundle()
    if not b or "AppTranslocation" in b or b.startswith("/Volumes/"):
        return "Перетащите uRub в «Программы» и откройте оттуда, тогда обновления будут ставиться сами."
    return "" if os.access(os.path.dirname(b), os.W_OK) and os.access(b, os.W_OK) else "Нет прав на запись в папку программы"


class Updater:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"state": "idle", "current": paths.VERSION, "latest": None, "notes": "", "progress": 0, "error": None, "page": PAGE}
        self.file = None
        self.busy = False

    def auto(self):
        return bool(paths.read_json("prefs.json", {}).get("auto_update", True))

    def status(self):
        return dict(self.state, auto=self.auto())

    def start(self, download=None):
        """Проверить в фоне; download — сразу скачать (по умолчанию — если включено автообновление)."""
        with self.lock:
            if self.busy or self.state["state"] == "ready":
                return
            self.busy = True
        threading.Thread(target=self._job, args=(self.auto() if download is None else download,), daemon=True).start()

    def _job(self, download):
        try:
            self.state.update(state="checking", error=None)
            with _open(API) as r:
                j = json.loads(r.read().decode("utf-8"))
            latest = str(j["tag_name"]).lstrip("v")
            self.state["latest"] = latest
            if _vt(latest) <= _vt(paths.VERSION):
                self.state["state"] = "latest"
                return
            self.state["notes"] = (j.get("body") or "").split("**Скачать")[0].strip()
            a, why = _asset(j.get("assets") or []), can_install()
            if why or not a:
                self.state.update(state="manual", error=why or "Для этой системы установщика нет")
                return
            if not download:
                self.state["state"] = "available"
                return
            self._download(a)
        except Exception as e:
            self.state.update(state="error", error="Не удалось проверить или скачать обновление: %s" % e)
        finally:
            self.busy = False

    def _download(self, a):
        d = os.path.join(paths.config_dir(), "updates")
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, os.path.basename(a["name"]))
        want = str(a.get("digest") or "")
        if not want.startswith("sha256:"):
            raise ValueError("у файла нет контрольной суммы")
        for f in os.listdir(d):
            if f != os.path.basename(dst):
                try:
                    os.remove(os.path.join(d, f))
                except OSError:
                    pass
        self.state.update(state="downloading", progress=0)
        if not (os.path.isfile(dst) and _sha(dst) == want[7:]):
            with _open(a["browser_download_url"], 60) as r, open(dst + ".part", "wb") as f:
                got = 0
                while True:
                    b = r.read(1 << 18)
                    if not b:
                        break
                    f.write(b)
                    got += len(b)
                    self.state["progress"] = round(got / max(a["size"], 1), 3)
            if _sha(dst + ".part") != want[7:]:
                os.remove(dst + ".part")
                raise ValueError("файл повреждён при загрузке")
            os.replace(dst + ".part", dst)
        self.file = dst
        self.state.update(state="ready", progress=1)

    def install(self, relaunch=True):
        """Запустить установку скачанного обновления. После этого программа должна закрыться."""
        if self.state["state"] != "ready" or not self.file:
            raise ValueError("Обновление ещё не скачано")
        if sys.platform.startswith("win"):
            env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
            subprocess.Popen([self.file, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS",
                              "/RELAUNCH=%d" % (1 if relaunch else 0)], env=env, close_fds=True,
                             creationflags=0x00000008 | 0x00000200, cwd=os.path.dirname(self.file))
        else:
            b = _bundle()
            sh = os.path.join(os.path.dirname(self.file), "install.sh")
            with open(sh, "w", encoding="utf-8") as f:
                f.write(MAC_SH)
            subprocess.Popen(["/bin/bash", sh, str(os.getpid()), self.file, b, "1" if relaunch else "0"], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.state["state"] = "installing"


MAC_SH = r'''#!/bin/bash
# обновление uRub: дождаться закрытия, заменить программу, при неудаче вернуть старую
PID="$1"; DMG="$2"; APP="$3"; RELAUNCH="$4"
for i in $(seq 1 100); do kill -0 "$PID" 2>/dev/null || break; sleep 0.2; done
MNT="$(mktemp -d /tmp/urub.XXXXXX)"
hdiutil attach "$DMG" -nobrowse -readonly -mountpoint "$MNT" >/dev/null || exit 1
rm -rf "$APP.new"
if ditto "$MNT/uRub.app" "$APP.new" && [ -x "$APP.new/Contents/MacOS/uRub" ]; then
  rm -rf "$APP.old"
  if mv "$APP" "$APP.old"; then
    if mv "$APP.new" "$APP"; then rm -rf "$APP.old"; else mv "$APP.old" "$APP"; fi
  fi
fi
rm -rf "$APP.new"
hdiutil detach "$MNT" >/dev/null 2>&1; rmdir "$MNT" 2>/dev/null
xattr -dr com.apple.quarantine "$APP" 2>/dev/null
"$APP/Contents/MacOS/urub-cli" --install-panel --if-needed >/dev/null 2>&1
[ "$RELAUNCH" = "1" ] && open "$APP"
rm -f "$DMG"
'''


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


UPDATER = Updater()
