# -*- mode: python ; coding: utf-8 -*-
# Сборка uRub (бывший Jilo):  pyinstaller jilo.spec
# Внутри две программы: uRub (окно) и urub-cli (движок для панели Premiere, без окна).
import re
import sys
from PyInstaller.utils.hooks import collect_data_files

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")

VERSION = re.search(r'VERSION = "([^"]+)"', open("jilo/paths.py", encoding="utf-8").read()).group(1)
datas = [("jilo/ui", "jilo/ui"), ("jilo/premiere", "jilo/premiere"), ("jilo/models", "jilo/models")]
datas += collect_data_files("certifi")
datas += collect_data_files("imageio_ffmpeg")        # встроенный ffmpeg

a = Analysis(
    ["run_jilo.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=["jilo.core", "jilo.server", "jilo.app", "jilo.cli", "jilo.enhance", "jilo.neural", "jilo.panel", "jilo.updater",
                   "onnxruntime", "certifi"],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "pandas", "scipy"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = "assets/urub.icns" if IS_MAC else "assets/urub.ico"
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="uRub", console=False, icon=icon,
          upx=False, target_arch=None)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="urub-cli", console=True, icon=icon,
          upx=False, target_arch=None)
coll = COLLECT(exe, cli, a.binaries, a.datas, name="uRub", upx=False)
if IS_MAC:
    # bundle_identifier прежний: для macOS это та же программа, просто с новым именем
    app = BUNDLE(coll, name="uRub.app", icon=icon, bundle_identifier="tj.asiaplus.jilo",
                 info_plist={"CFBundleName": "uRub", "CFBundleDisplayName": "uRub",
                             "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
                             "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "11.0"})
