# -*- coding: utf-8 -*-
"""uRub — папки, версия, настройки."""
import json
import os
import sys

VERSION = "2.0.1"
REPO = "umarzvision/urub"


def resource_dir():
    base = getattr(sys, "_MEIPASS", None)
    return os.path.join(base, "jilo") if base else os.path.dirname(os.path.abspath(__file__))


def config_dir():
    if os.environ.get("URUB_CONFIG"):
        d = os.environ["URUB_CONFIG"]
    elif sys.platform.startswith("win"):
        d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "uRub")
    elif sys.platform == "darwin":
        d = os.path.expanduser("~/Library/Application Support/uRub")
    else:
        d = os.path.expanduser("~/.config/uRub")
    os.makedirs(d, exist_ok=True)
    return d


def read_json(name, default):
    try:
        with open(os.path.join(config_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(name, data):
    p = os.path.join(config_dir(), name)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)


def cli_command():
    """Команда, которой панель Premiere запускает движок."""
    if getattr(sys, "frozen", False):
        d = os.path.dirname(sys.executable)
        return [os.path.join(d, "urub-cli.exe" if sys.platform.startswith("win") else "urub-cli")]
    return [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run_jilo.py")]
