# -*- coding: utf-8 -*-
"""uRub — установка панели в Premiere Pro (расширение CEP)."""
import glob
import json
import os
import shutil
import subprocess
import sys

from . import paths

PANEL_ID = "com.umarz.urub"


def cep_dir():
    if os.environ.get("URUB_CEP"):
        return os.environ["URUB_CEP"]
    if sys.platform.startswith("win"):
        return os.path.join(os.environ.get("APPDATA", ""), "Adobe", "CEP", "extensions")
    return os.path.expanduser("~/Library/Application Support/Adobe/CEP/extensions")


def premiere_present():
    if sys.platform.startswith("win"):
        roots = {os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", r"C:\Program Files")}
        return any(glob.glob(os.path.join(r, "Adobe", "Adobe Premiere Pro*")) for r in roots if r)
    if sys.platform == "darwin":
        return bool(glob.glob("/Applications/Adobe Premiere Pro*"))
    return False


def status():
    d = os.path.join(cep_dir(), PANEL_ID)
    ver = None
    try:
        with open(os.path.join(d, "config.json"), encoding="utf-8") as f:
            c = json.load(f)
        ver = c.get("version")
        same = c.get("cmd") == paths.cli_command()
    except Exception:
        same = False
    return {"installed": os.path.isfile(os.path.join(d, "index.html")), "version": ver,
            "current": bool(ver == paths.VERSION and same), "premiere": premiere_present()}


def install():
    src = os.path.join(paths.resource_dir(), "premiere", PANEL_ID)
    dst = os.path.join(cep_dir(), PANEL_ID)
    os.makedirs(cep_dir(), exist_ok=True)
    if os.path.isdir(dst):
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)
    shutil.copyfile(os.path.join(paths.resource_dir(), "ui", "enhance-ui.js"), os.path.join(dst, "js", "enhance-ui.js"))
    with open(os.path.join(dst, "config.json"), "w", encoding="utf-8") as f:
        json.dump({"cmd": paths.cli_command(), "version": paths.VERSION}, f, ensure_ascii=False)
    # панель не подписана сертификатом Adobe — разрешаем такие расширения для текущего пользователя
    if sys.platform.startswith("win"):
        import winreg
        for v in range(9, 15):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Adobe\CSXS.%d" % v) as k:
                winreg.SetValueEx(k, "PlayerDebugMode", 0, winreg.REG_SZ, "1")
    elif sys.platform == "darwin":
        for v in range(9, 15):
            subprocess.run(["defaults", "write", "com.adobe.CSXS.%d" % v, "PlayerDebugMode", "1"], check=False)
    return dst


def remove():
    shutil.rmtree(os.path.join(cep_dir(), PANEL_ID), ignore_errors=True)


def refresh():
    """При запуске программы: поставить или обновить панель, если на компьютере есть Premiere."""
    try:
        if not getattr(sys, "frozen", False) or "AppTranslocation" in sys.executable or sys.executable.startswith("/Volumes/"):
            return
        s = status()
        if (s["installed"] or (s["premiere"] and not paths.read_json("prefs.json", {}).get("panel_removed"))) and not s["current"]:
            install()
    except Exception as e:
        print("uRub: панель Premiere не обновилась: %s" % e, file=sys.stderr)
