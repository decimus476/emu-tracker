# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""File and folder pickers: the desktop's own where possible."""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# File dialogs: the desktop's own where possible
# --------------------------------------------------------------------------
# Platform-theme plugins whose file dialogs are the desktop's own.
NATIVE_DIALOG_THEMES = {"xdgdesktopportal", "flatpak", "snap", "kde", "gtk3", "gnome"}
GTK_DESKTOPS = {"GNOME", "XFCE", "CINNAMON", "MATE", "UNITY", "BUDGIE", "PANTHEON", "LXDE"}
_native_dialogs = True      # set by choose_platform_theme(); False = try kdialog / zenity


def _theme_keys():
    """Names of the platform-theme plugins this Qt can actually load (e.g. kde, gtk3,
    xdgdesktopportal). A Qt 5 plugin such as qt5ct isn't loadable by Qt 6, so isn't listed."""
    from PySide6.QtCore import QLibraryInfo, QPluginLoader
    dirs = [QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)]
    dirs += [d for d in os.environ.get("QT_PLUGIN_PATH", "").split(os.pathsep) if d]
    keys = set()
    for d in dirs:
        folder = Path(d) / "platformthemes"
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            meta = QPluginLoader(str(f)).metaData().get("MetaData", {})
            keys.update(str(k).lower() for k in meta.get("Keys", []))
    return keys


def _portal_has_file_chooser():
    """True if xdg-desktop-portal is running (or startable) with a backend that shows file
    dialogs. Without one, Qt's portal theme falls back to its own dialog."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        from PySide6.QtDBus import QDBusConnection, QDBusInterface
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return False
        iface = QDBusInterface("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                               "org.freedesktop.DBus.Introspectable", bus)
        iface.setTimeout(3000)
        args = iface.call("Introspect").arguments()
        return bool(args) and "org.freedesktop.portal.FileChooser" in str(args[0])
    except Exception:
        return False


def choose_platform_theme():
    """Linux: pick a Qt platform theme that gives the desktop's own file dialogs. Must run
    before QApplication is created. A theme the user set in QT_QPA_PLATFORMTHEME is kept if
    Qt can load it; one it can't (e.g. qt5ct, a Qt 5 plugin) is replaced, since Qt would
    otherwise silently use its own dialogs."""
    global _native_dialogs
    if not sys.platform.startswith("linux"):
        return
    keys = _theme_keys()
    wanted = os.environ.get("QT_QPA_PLATFORMTHEME", "").strip()
    if wanted:
        names = [n.lower() for n in re.split(r"[;:]", wanted) if n.strip()]
        usable = [n for n in names if n in keys]
        if usable:
            _native_dialogs = usable[0] in NATIVE_DIALOG_THEMES
            return
        print(f"QT_QPA_PLATFORMTHEME={wanted} isn't available to Qt 6; choosing another theme.",
              file=sys.stderr)
        del os.environ["QT_QPA_PLATFORMTHEME"]
    desktops = {d.upper() for d in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")}
    if "xdgdesktopportal" in keys and _portal_has_file_chooser():
        os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
    elif "kde" in keys and "KDE" in desktops:
        os.environ["QT_QPA_PLATFORMTHEME"] = "kde"
    elif "gtk3" in keys and desktops & GTK_DESKTOPS:
        os.environ["QT_QPA_PLATFORMTHEME"] = "gtk3"
    else:
        _native_dialogs = False


def _dialog_tool():
    """kdialog or zenity, whichever suits this desktop and is installed; None if neither."""
    import shutil
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    for tool in (("kdialog", "zenity") if kde else ("zenity", "kdialog")):
        if shutil.which(tool):
            return tool
    return None


def _clean_process_env(proc):
    """Give a QProcess the environment without the bundle's library paths (T.child_env)."""
    env = T.child_env()
    if env is None:
        return
    from PySide6.QtCore import QProcessEnvironment
    penv = QProcessEnvironment()
    for name, value in env.items():
        penv.insert(name, value)
    proc.setProcessEnvironment(penv)


def open_url(url):
    """Open a web page or folder in the user's browser / file manager. In a bundled Linux
    build, Qt would start xdg-open with the bundle's library paths, and the file manager
    (Dolphin, kde-open, gio...) fails to load. So start xdg-open with a clean environment."""
    if T.child_env() is not None and sys.platform.startswith("linux"):
        from PySide6.QtCore import QProcess
        proc = QProcess()
        proc.setProgram("xdg-open")
        proc.setArguments([url.toLocalFile() if url.isLocalFile() else url.toString()])
        _clean_process_env(proc)
        started = proc.startDetached()          # True/False, or (ok, pid) in some PySide6 versions
        if started[0] if isinstance(started, tuple) else started:
            return
    QDesktopServices.openUrl(url)


def _run_dialog_tool(parent, args):
    """Run kdialog / zenity without freezing the window. Returns the chosen path, "" if the
    user cancelled, or None if the tool didn't work (then Qt's own dialog is used)."""
    from PySide6.QtCore import QEventLoop, QProcess
    proc = QProcess()
    _clean_process_env(proc)
    loop = QEventLoop()
    proc.finished.connect(loop.quit)
    proc.errorOccurred.connect(lambda _e: loop.quit())
    win = parent.window() if parent else None
    if win:
        win.setEnabled(False)               # the external dialog isn't modal to our window
    try:
        proc.start(args[0], args[1:])
        if proc.waitForStarted(5000):
            loop.exec()
    finally:
        if win:
            win.setEnabled(True)
    if proc.state() != QProcess.ProcessState.NotRunning or proc.exitStatus() != QProcess.ExitStatus.NormalExit:
        proc.kill()
        return None
    if proc.exitCode() == 1:                # both tools: 1 = cancelled
        return ""
    if proc.exitCode() != 0:
        return None
    return bytes(proc.readAllStandardOutput()).decode(errors="replace").strip()


def pick_directory(parent, title, start):
    tool = None if _native_dialogs else _dialog_tool()
    if tool:
        args = ([tool, "--title", title, "--getexistingdirectory", start] if tool == "kdialog" else
                [tool, "--file-selection", "--directory", f"--title={title}",
                 f"--filename={start.rstrip('/')}/"])
        got = _run_dialog_tool(parent, args)
        if got is not None:
            return got
    return QFileDialog.getExistingDirectory(parent, title, start)


def pick_json_file(parent, title, start, save=False):
    """Open/save dialog for a .json file. Returns the path, or "" if cancelled."""
    return pick_file(parent, title, start, "JSON files", ["*.json"], save)


def pick_file(parent, title, start, label, patterns, save=False):
    """Open/save dialog for files matching `patterns` (e.g. ["*.png", "*.jpg"]), described as
    `label`, with the desktop's own dialog where possible. Returns the path, or "" if cancelled."""
    globs = " ".join(patterns)
    tool = None if _native_dialogs else _dialog_tool()
    if tool:
        if tool == "kdialog":
            args = [tool, "--title", title, "--getsavefilename" if save else "--getopenfilename",
                    start, f"{globs}|{label}"]
        else:
            args = [tool, "--file-selection", f"--title={title}", f"--filename={start}",
                    f"--file-filter={label} | {globs}", "--file-filter=All files | *"]
            if save:
                args.append("--save")
        got = _run_dialog_tool(parent, args)
        if got is not None:
            if got and save and tool == "zenity" and Path(got).exists():   # older zenity doesn't ask
                ok = QMessageBox.question(parent, _base.APP_NAME, f"{got} already exists. Replace it?")
                if ok != QMessageBox.StandardButton.Yes:
                    return ""
            return got
    if save:
        return QFileDialog.getSaveFileName(parent, title, start, f"{label} ({globs})")[0]
    return QFileDialog.getOpenFileName(parent, title, start, f"{label} ({globs})")[0]


from . import base as _base  # noqa: E402,F401  (used inside functions; imported last)
