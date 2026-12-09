# -*- mode: python -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# PyInstaller spec shared by the AppImage, Windows and macOS builds.
#   pyinstaller packaging/pyinstaller/emutracker.spec
# Output: dist/emutracker/ (a folder with the program and Qt), plus "Emu Tracker.app" on macOS.
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))              # so collect_submodules finds emutracker
VERSION = re.search(r'^__version__ = "([^"]+)"', (ROOT / "src" / "emutracker" / "__init__.py").read_text(), re.M).group(1)
icon_name = {"win32": "emutracker.ico", "darwin": "emutracker.icns"}.get(sys.platform)
icon = str(ROOT / "assets" / icon_name) if icon_name and (ROOT / "assets" / icon_name).exists() else None

a = Analysis(
    [str(ROOT / "packaging" / "pyinstaller" / "entry.py")],   # see entry.py for why not emutracker_gui.py
    pathex=[str(ROOT / "src")],
    datas=[(str(ROOT / "assets" / "emutracker.png"), "assets"),     # not the source artwork
           (str(ROOT / "assets" / "trivia.txt"), "assets"),
           (str(ROOT / "definitions" / "emulators.json"), "definitions"),     # the emulator list
           (str(ROOT / "assets" / "fonts"), "assets/fonts")],
    # every module of the package: tracker loads them by name, which PyInstaller can't see
    hiddenimports=collect_submodules("emutracker") + ["certifi", "py7zr"],
    # Qt modules the app doesn't use (smaller download)
    excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtQuickWidgets", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtPdf",
              "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtConcurrent",
              "PySide6.QtXml", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtUiTools"],
)
if sys.platform.startswith("linux"):
    # Use the system's fontconfig / freetype: a bundled (older) fontconfig can't read the
    # newer font settings of current distros and prints errors. Every desktop has them.
    SYSTEM_LIBS = ("libfontconfig.so", "libfreetype.so")
    a.binaries = [b for b in a.binaries if not Path(b[0]).name.startswith(SYSTEM_LIBS)]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="emutracker",
          console=False, icon=icon, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="emutracker", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(coll, name="Emu Tracker.app", icon=icon, bundle_identifier="io.github.emutracker",
                 version=VERSION,
                 info_plist={"CFBundleShortVersionString": VERSION, "NSHighResolutionCapable": True})
