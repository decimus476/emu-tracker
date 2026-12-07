#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
# Emu Tracker is free software under the GNU General Public License, version 3 or later;
# it comes with NO WARRANTY. See the LICENSE file for details.
"""
emutracker.gui - Emu Tracker's retro (SNES-styled) desktop app.

Run it:
    python3 emutracker_gui.py    (from the project folder, after: pip install PySide6;
                                  optional: certifi, py7zr)
    nix run .                    (NixOS / Nix, from the project folder)
    emutracker                   (when installed from a package)

emutracker.tracker (tracker.py beside this file) does all the real work (fetching releases,
downloading, verifying, archiving). The GUI keeps its own settings and caches release data
and icons in the usual per-user folders for each OS (see config_dirs() below).
Downloads use the same folder layout, manifests and archive as the command-line script, so
both can be used on the same download folder.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from itertools import count
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QImage,
                           QImageReader, QPainter, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
                               QStackedWidget, QTableWidget, QTabWidget, QTextBrowser, QVBoxLayout,
                               QWidget)

HERE = Path(__file__).resolve().parent         # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from . import __version__  # noqa: E402
from . import tracker as T  # noqa: E402

APP_NAME = "Emu Tracker"
APP_ID = "emutracker"
OLD_APP_IDS = ("emu-tracker",)              # before 1.7.0: still accepted in Backup files
# The project's GitHub repository ("owner/repo"). Set this when the project is published:
# it switches on the app-update check and downloading the emulator list from
# definitions/emulators.json. EMUTRACKER_REPO overrides it (for testing).
APP_REPO = T.APP_REPO
FROZEN = getattr(sys, "frozen", False)      # running from a PyInstaller build


def resource(name):
    """A file shipped with the app (assets/...): next to this script, inside a PyInstaller
    bundle, or in the installed share folder."""
    for base in (Path(getattr(sys, "_MEIPASS", PROJECT)), PROJECT):
        p = base / "assets" / name
        if p.exists():
            return p
    return None


def _use_bundled_certs():
    """HTTPS certificates for bundled builds. A Python packaged with PyInstaller looks for
    the CA bundle where its build machine kept it, which often doesn't exist on the user's
    system (macOS never has one), so every download would fail. certifi ships its own."""
    if os.environ.get("SSL_CERT_FILE"):
        return
    if FROZEN or sys.platform in ("darwin", "win32"):
        try:
            import certifi
            os.environ["SSL_CERT_FILE"] = certifi.where()
        except ImportError:
            pass


_use_bundled_certs()


T.prefer_ipv4()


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
                ok = QMessageBox.question(parent, APP_NAME, f"{got} already exists. Replace it?")
                if ok != QMessageBox.StandardButton.Yes:
                    return ""
            return got
    if save:
        return QFileDialog.getSaveFileName(parent, title, start, f"{label} ({globs})")[0]
    return QFileDialog.getOpenFileName(parent, title, start, f"{label} ({globs})")[0]


# --------------------------------------------------------------------------
# Where the GUI keeps its own files
# --------------------------------------------------------------------------
def config_dirs():
    """(settings folder, cache folder): see tracker.app_dirs (the CLI reads them too)."""
    return T.app_dirs()


def set_data_dirs():
    """Set the folders below from T.app_dirs(): at import, and again in main() when the chosen
    data folder isn't there and this run uses this computer's instead (T.DATA_FALLBACK)."""
    global CONFIG_DIR, CACHE_DIR, CONFIG_FILE, RELEASE_CACHE, PROJECT_CACHE, DEFS_CACHE, ICON_DIR, USER_ICON_DIR
    CONFIG_DIR, CACHE_DIR = config_dirs()
    CONFIG_FILE = CONFIG_DIR / "gui.json"
    RELEASE_CACHE = CACHE_DIR / "releases.json"
    PROJECT_CACHE = CACHE_DIR / "projects.json"    # {entry id: {"archived": bool, "checked": time}}
    DEFS_CACHE = CACHE_DIR / "definitions.json"    # last emulator list downloaded from APP_REPO
    ICON_DIR = CACHE_DIR / "icons"
    USER_ICON_DIR = CONFIG_DIR / "icons"           # your own icons: <kind>_<key>.png, always used


set_data_dirs()
PROJECT_RECHECK = 7 * 86400                        # ask again whether a repository is archived weekly
REMOTE_CHECK_EVERY = 24 * 3600                   # app update + emulator list: once a day
AUTO_CHECK_AFTER = 6 * 3600        # re-check releases on start-up when older than this
FRESH_FOR_DOWNLOAD = 3600          # a cached release older than this is re-fetched before downloading

DEFAULTS = {"root": "", "token": "", "keep_archived": 3, "old_versions": "archive",
            # folders of their own (T.FOLDER_SETTINGS; "" = <root>/emulators, /launchers...)
            "emulators_folder": "", "launchers_folder": "", "tools_folder": "",
            "show_oses": list(T.ALL_OSES), "show_extras": False, "jobs": 3, "channels": {},
            "unpack": None,             # None = as in the download folder's selection.json (else off)
            "favorites": [], "hidden": [], "last_remote_check": 0,
            "collection": "normal",      # normal / hoard_lite / hoard - what Download all / Update all cover
            "show_trivia": True,         # retro trivia in the banner
            "theme": "snes"}             # colour theme (THEMES)
# The rows under Settings > Download location: their titles and default folder names
FOLDER_TITLES = {"emulator": "Emulators", **{k: s["title"] for k, s in T.SIDE_LISTS.items()}}
FOLDER_DIRS = {"emulator": T.EMULATORS_DIR, **{k: s["dir"] for k, s in T.SIDE_LISTS.items()}}
FOLDER_WHAT = {"emulator": "emulators", **{k: s["what"] for k, s in T.SIDE_LISTS.items()}}   # in messages

COLLECTIONS = {
    "normal": ("Normal", "Download all",
               "Download all / Update all cover the stable builds of the emulators on the current tab, "
               "without extra files."),
    "hoard_lite": ("Data hoard lite", "Hoard lite",
                   "Download all / Update all cover every emulator, launcher AND tool, stable AND nightly "
                   "builds, without extra files."),
    "hoard": ("Data hoard", "Hoard everything",
              "Download all / Update all cover every emulator, launcher and tool, stable and nightly builds, "
              "PLUS extra files (source code, debug symbols, checksums, libretro cores, servers...)."),
}

# This computer, and the app's own repository: shared with the command line, so they live in
# tracker.py; the names here are short aliases.
linux_distro, linux_order, app_repo, version_tuple = T.linux_distro, T.linux_order, T.app_repo, T.version_tuple
HOST_OS, HOST_CPU, best_for_this_pc = T.HOST_OS, T.HOST_CPU, T.best_for_this_pc


class Config(dict):
    """The GUI's settings (gui.json in the settings folder: ~/.config/emutracker/, or the data
    folder chosen in Settings > App data)."""

    _root_for = (None, None)          # (chosen folder, its emulators folder), for root

    def __init__(self):
        super().__init__(json.loads(json.dumps(DEFAULTS)))
        try:
            self.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.pop("bios_folder", None)    # setting of the BIOS checker (removed after 1.4.0)

    def save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = dict(self)
        if T.token_kept_apart():         # settings on a drive or NAS, token kept on this computer
            data.pop("token", None)      # (in github_token.txt only)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)         # holds the GitHub token (no effect on Windows)
        except OSError:
            pass
        tmp.replace(CONFIG_FILE)

    @property
    def chosen(self):
        """The download folder you chose (it holds emulators/, launchers/, tools/)."""
        return Path(self["root"]).expanduser() if self.get("root") else None

    @property
    def root(self):
        """The emulators folder - what tracker calls root: the folder of their own if
        they have one, else the one inside the chosen folder. Worked out once per setting:
        it looks at the disk, and this is asked for often."""
        chosen = self.chosen
        if chosen is None:
            return None
        own = self.get("emulators_folder") or ""
        if self._root_for[0] != (chosen, own):
            self._root_for = ((chosen, own), Path(own).expanduser() if own else T.emulators_folder(chosen))
        return self._root_for[1]


# --------------------------------------------------------------------------
# One emulator, launcher or tool
# --------------------------------------------------------------------------
class Entry:
    """One emulator, launcher or tool as the app sees it: its kind ("emulator" / "launcher"
    / "tool"), key and definition (cfg, from tracker), plus helpers for its name, folders
    and search text."""
    def __init__(self, kind, key, cfg):
        self.kind, self.key, self.cfg = kind, key, cfg
        self.id = f"{kind}:{key}"

    @property
    def name(self):
        return self.cfg["name"]

    def base(self, root):
        """The folder its own folder goes in: emulators/, launchers/ or tools/."""
        return T.folder_of(root, self.kind)

    def folder(self, root):
        return self.base(root) / self.name

    @property
    def nightly_ok(self):
        return self.cfg.get("source") in T.NIGHTLY_SOURCES and not self.cfg.get("retired") \
            and not self.cfg.get("manual")

    @property
    def nightly_label(self):
        return self.cfg.get("nightly_label", "nightly")

    @property
    def subtitle(self):
        if self.kind != "emulator":          # launchers and tools describe themselves
            return f"{self.cfg.get('about', '')}  -  {self.cfg.get('platforms', '')}".strip(" -") \
                or f"custom {T.CUSTOM_WHAT[self.kind]}"
        return ", ".join(self.cfg.get("systems") or []) or "custom emulator"

    def search_text(self):
        return " ".join([self.name, self.key, self.subtitle, self.cfg.get("note", "")]).lower()


# --------------------------------------------------------------------------
# Cached release data (~/.cache/emutracker/releases.json)
# --------------------------------------------------------------------------
class ReleaseStore:
    """The latest release of every entry and channel, as last checked - kept in memory and saved
    to releases.json in the cache folder, so the app shows them at once on the next start."""
    def __init__(self):
        self.lock = threading.Lock()
        self.data = {}           # "<entry id>|<channel>" -> {"rel", "error", "fetched"}
        try:
            raw = json.loads(RELEASE_CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        for k, v in raw.items():
            try:
                r = v.get("rel")
                rel = T.Release(r["version"], r["key"], [T.Asset(**a) for a in r["assets"]],
                                notes=r.get("notes", ""), date=r.get("date", ""),
                                url=r.get("url", "")) if r else None
                # saved by a version without release notes / dates: check it again at start-up
                fetched = v.get("fetched", 0) if not r or "notes" in r else 0
                self.data[k] = {"rel": rel, "error": v.get("error", ""), "fetched": fetched}
            except (KeyError, TypeError):
                continue

    @staticmethod
    def _k(eid, nightly):
        return f"{eid}|{'nightly' if nightly else 'stable'}"

    def get(self, eid, nightly):
        with self.lock:
            return self.data.get(self._k(eid, nightly))

    def put(self, eid, nightly, rel, error):
        """Remember a check's result (release or error) and save the whole cache to disk."""
        with self.lock:
            self.data[self._k(eid, nightly)] = {"rel": rel, "error": error, "fetched": time.time()}
            snapshot = {k: {"rel": asdict(v["rel"]) if v["rel"] else None, "error": v["error"],
                            "fetched": v["fetched"]} for k, v in self.data.items()}
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = RELEASE_CACHE.with_suffix(".tmp")
            tmp.write_text(json.dumps(snapshot), encoding="utf-8")
            tmp.replace(RELEASE_CACHE)
        except OSError:
            pass

    def oldest(self, pairs):
        """The oldest check time among (entry, nightly) pairs (0 = never checked)."""
        ages = [(self.get(e.id, n) or {}).get("fetched", 0) for e, n in pairs]
        return min(ages, default=0)


# --------------------------------------------------------------------------
# What's on disk vs. the latest release
# --------------------------------------------------------------------------
def channel_records(entry, root, nightly):
    if not root:
        return {}
    manifest = T.load_manifest(entry.folder(root))
    return T.channel_state(manifest, "nightly" if nightly else "stable")["files"]


def _current(rec, rel, a=None):
    sigs = {a.sig} if a is not None else {x.sig for x in rel.assets}
    return rec.get("key") == rel.key or (rec.get("sig") and rec.get("sig") in sigs - {""})


def asset_state(entry, rel, a, records, root, nightly):
    """("have", version) / ("old", version) / ("", "") for one file of the latest release."""
    rp = T.asset_rel_path(entry.cfg, a, nightly)
    rec = records.get(rp)
    if rec and (entry.folder(root) / rp).exists() and _current(rec, rel, a):
        return "have", rec.get("version", "")
    slot, cpu = T.file_group(rp, a.os), T.detect_cpu(a.name)
    for p, r in records.items():
        if T.file_group(p, T.record_os(p, r)) == slot and not _current(r, rel) \
                and T.detect_cpu(p.rsplit("/", 1)[-1]) == cpu:
            return "old", r.get("version", "")
    return "", ""


ALL_FILES = "*all*"          # queue "names" meaning: every build of the latest release
ALL_WITH_EXTRAS = "*all+extras*"   # ... plus the extra files (data hoard mode)


def all_file_names(rel, oses, extras=False):
    """Every build of a release for these operating systems. extras: also the extra files
    (source code, debug symbols, checksums...), including ones not tied to an OS."""
    return {a.name for a in rel.assets
            if (a.os in oses and (extras or not a.extra)) or (extras and a.extra and a.os == "Other")}


def outdated_names(entry, rel, records, nightly):
    """Files of the latest release that replace older files on disk (one per old file)."""
    names = set()
    for rp, rec in records.items():
        if _current(rec, rel):
            continue
        os_name = T.record_os(rp, rec)
        slot = T.file_group(rp, os_name)
        cands = [a for a in rel.assets
                 if a.os == os_name and T.file_group(T.asset_rel_path(entry.cfg, a, nightly), a.os) == slot]
        if not cands:
            continue
        old_name = rp.rsplit("/", 1)[-1]
        old_cpu, old_ext = T.detect_cpu(old_name), old_name.lower().rsplit(".", 1)[-1]

        def score(a):
            return ((T.asset_rel_path(entry.cfg, a, nightly) == rp) * 4
                    + (T.detect_cpu(a.name) == old_cpu) * 2
                    + (a.name.lower().rsplit(".", 1)[-1] == old_ext))
        names.add(max(cands, key=score).name)
    return names


# --------------------------------------------------------------------------
# Thread -> GUI plumbing
# --------------------------------------------------------------------------
class Bridge(QObject):
    """Qt signals the background threads use to tell the window what happened (Qt widgets may
    only be changed from the main thread; a signal hands the news over safely)."""
    log = Signal(str)
    release_ready = Signal(str, bool)                 # entry id, nightly
    icon_ready = Signal(str, bytes)
    job_state = Signal(int, str, str)                 # job id, state, detail
    file_start = Signal(int, str, str, object, object)  # job, file key, name, total, already
    file_update = Signal(int, str, object)
    file_status = Signal(int, str, str)
    file_finish = Signal(int, str, bool)
    entry_changed = Signal(str)
    verify_done = Signal(str, bool)                   # kind, all OK?
    token_checked = Signal(object, str)
    app_update = Signal(str, str, str)                # latest version, page url, error
    definitions = Signal(object, str)                 # data, error
    usage_ready = Signal(object)                      # {entry id: (current bytes, archived bytes)}
    trim_done = Signal(int, object)                   # versions removed, bytes freed
    move_done = Signal(str, int, object)              # kind, folders moved, problems (list of text)


class GuiStream:
    """sys.stdout replacement: whole lines from any thread go to the activity log."""

    def __init__(self, bridge, real):
        self.bridge, self.real, self.local = bridge, real, threading.local()
        self.encoding = "utf-8"

    def write(self, text):
        """Pass printed text on to the Activity log, a whole line at a time (each thread keeps its
        own unfinished line), and to the real terminal if there is one."""
        buf = getattr(self.local, "buf", "") + text
        *lines, rest = buf.split("\n")
        self.local.buf = rest
        for line in lines:
            if line.strip():
                self.bridge.log.emit(line.rstrip())
        if self.real:
            try:
                self.real.write(text)
            except Exception:
                pass
        return len(text)

    def flush(self):
        if self.real:
            try:
                self.real.flush()
            except Exception:
                pass

    def isatty(self):
        return False


class JobCancelled(Exception):
    """Raised inside a download when you press Cancel (the partial file is deleted)."""


def make_progress_cls(bridge, job_id, worker):
    """A drop-in for tracker.Progress that reports to the download queue panel, and
    stops the download when the job is paused (partial file kept, resumed later) or
    cancelled (partial file deleted)."""
    def check():
        flag = worker.flags.get(job_id)
        if flag == "pause":
            raise T.DownloadInterrupted("paused")
        if flag == "cancel":
            raise JobCancelled("cancelled")

    class GuiProgress:
        """Download progress for one job, in the shape tracker's process() expects: reports
        each file's progress to the Downloads panel, and stops the download when the job
        is paused or cancelled."""
        def __init__(self, planned_sizes):
            self.lock, self.done, self.last = threading.Lock(), {}, {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def start(self, key, name, total, already=0):
            worker.part_keys.setdefault(job_id, set()).add(key)
            check()
            with self.lock:
                self.done[key], self.last[key] = already, 0.0
            bridge.file_start.emit(job_id, key, name, total or 0, already)

        def update(self, key, nbytes):
            check()
            with self.lock:
                self.done[key] += nbytes
                now = time.monotonic()
                if now - self.last[key] < 0.1:
                    return
                self.last[key], done = now, self.done[key]
            bridge.file_update.emit(job_id, key, done)

        def status(self, key, text):
            bridge.file_status.emit(job_id, key, text)

        def finish(self, key, ok=True):
            bridge.file_finish.emit(job_id, key, ok)

        def print_above(self, text):
            print(text)
    return GuiProgress


# --------------------------------------------------------------------------
# Background work: release checks, downloads, icons
# --------------------------------------------------------------------------
class Worker:
    """Everything that runs in the background: release checks, downloads (a queue of jobs),
    icons, disk usage, app-update checks. Results go back to the window through
    the Bridge signals; nothing here touches widgets."""
    def __init__(self, cfg, store, bridge):
        self.cfg, self.store, self.bridge = cfg, store, bridge
        self.fetch_pool = ThreadPoolExecutor(4, thread_name_prefix="fetch")
        self.job_pool = ThreadPoolExecutor(2, thread_name_prefix="job")
        self.icon_pool = ThreadPoolExecutor(4, thread_name_prefix="icon")
        self.locks, self.locks_lock = {}, threading.Lock()
        self.status_lock = threading.Lock()
        self.job_ids = count(1)
        self.fetching = set()
        self.flags = {}          # job id -> "pause" / "cancel"
        self.jobs_info = {}      # job id -> (entry, nightly, names, label, exact), for Resume
        self.part_keys = {}      # job id -> partial-download paths it started
        self.projects_lock = threading.Lock()
        try:
            self.projects = json.loads(PROJECT_CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.projects = {}

    def project(self, eid):
        """What's known about a project's repository: {"archived": True/False} or {}."""
        with self.projects_lock:
            return dict(self.projects.get(eid) or {})

    def check_project(self, entry):
        """Find out (at most weekly) whether the repository is archived. Runs in a fetch thread;
        an error just keeps what was known before."""
        if self.project(entry.id).get("checked", 0) > time.time() - PROJECT_RECHECK:
            return
        try:
            archived = T.project_archived(entry.cfg)
        except Exception:
            return
        with self.projects_lock:
            self.projects[entry.id] = {"archived": archived, "checked": time.time()}
            snapshot = json.dumps(self.projects)
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = PROJECT_CACHE.with_suffix(".tmp")
            tmp.write_text(snapshot, encoding="utf-8")
            tmp.replace(PROJECT_CACHE)
        except OSError:
            pass

    # -- disk usage --
    def measure(self, entries):
        """Work out how much space each emulator's folder uses (in the background - on a
        network share, walking every folder takes a moment)."""
        root = self.cfg.root
        if not root:
            return

        def run():
            out = {}
            for e in entries:
                folder = e.folder(root)
                out[e.id] = T.folder_usage(folder) if folder.is_dir() else (0, 0)
            self.bridge.usage_ready.emit(out)
        self.fetch_pool.submit(run)

    def move_folder(self, kind, old, new):
        """Move everything in an emulators / launchers / tools folder to the new folder
        chosen for them (in the background: across drives it's a copy). Anything already in
        the new folder is left alone, and the old folder is removed if that empties it."""
        def run():
            moved, problems = 0, []
            try:
                new.mkdir(parents=True, exist_ok=True)
                for item in sorted(old.iterdir()):
                    if (new / item.name).exists():
                        # (the log is restarted in the new folder: the old one just stays)
                        if not item.name.startswith(T.LOG_FILE):
                            problems.append(f"{item.name}: already in {new} - left in {old}")
                        continue
                    try:
                        shutil.move(str(item), str(new / item.name))
                        moved += 1
                    except OSError as e:
                        problems.append(f"{item.name}: {e}")
                if not any(old.iterdir()):
                    old.rmdir()
            except OSError as e:
                problems.append(str(e))
            for line in problems:
                print(f"  !! moving {old} -> {new}: {line}")
            self.bridge.move_done.emit(kind, moved, problems)
        self.job_pool.submit(run)

    def trim(self, keep):
        """Apply the keep-last-N limit to every _archive folder (in the background)."""
        root = self.cfg.root

        def run():
            try:
                with T.COLLECTION_LOCK.hold(root):
                    n, freed = T.trim_archives(root, keep)
            except Exception as e:
                print(f"  !! trimming old versions: {e}")
                n, freed = -1, 0
            self.bridge.trim_done.emit(n, freed)
        self.job_pool.submit(run)

    # -- release checks --
    def fetch(self, entry, nightly):
        k = (entry.id, nightly)
        if k in self.fetching:
            return
        self.fetching.add(k)
        self.fetch_pool.submit(self._fetch, entry, nightly)

    def _fetch(self, entry, nightly):
        try:
            self.fetch_now(entry, nightly)
        finally:
            self.fetching.discard((entry.id, nightly))
            self.bridge.release_ready.emit(entry.id, nightly)

    def fetch_now(self, entry, nightly):
        """Check one entry's latest release now (in the calling thread), save the result in the
        release cache and the download folder's source health record, and return
        (release or None, error text)."""
        cfg = entry.cfg
        rel, err = None, ""
        if cfg.get("retired"):
            err = f"No longer available: {cfg['retired']}"
        elif cfg.get("manual"):
            err = f"Manual download: {cfg['manual']}"
        else:
            print(f"== Checking {entry.name}" + (f" ({entry.nightly_label})" if nightly else "") + " ==")
            try:
                rel = T.fetch_release(cfg, nightly)
                if rel is None:
                    err = "No download links configured"
            except Exception as e:
                err = T.github_error(cfg.get("repo", ""), e) if cfg.get("source") == "github" else str(e)
                print(f"  !! {entry.name}: {err}")
            root = self.cfg.root
            if root:
                with self.status_lock:
                    T.record_status(root, cfg, nightly, "failed" if err else "checked", err)
        self.store.put(entry.id, nightly, rel, err)
        if rel and not nightly:
            self.check_project(entry)
        return rel, err

    # -- downloads --
    def enqueue(self, entry, nightly, names, label, exact=False):
        """Queue a download. names: asset filenames, None = "update what I have", or
        ALL_FILES = every build of the latest release (for the OSes shown in Settings).
        exact: only these files from the cached listing, never re-matched to newer ones
        (used to unpack files already on disk)."""
        job_id = next(self.job_ids)
        self.jobs_info[job_id] = (entry, nightly, names, label, exact)
        self.bridge.job_state.emit(job_id, "queued", f"{entry.name}|{label}")
        self.job_pool.submit(self._job, job_id, entry, nightly, names, exact)
        return job_id

    def stop(self, job_id, how):
        """Pause or cancel a queued / running job. A running download stops at its next
        block of data."""
        self.flags[job_id] = how

    def resume(self, job_id):
        entry, nightly, names, label, exact = self.jobs_info[job_id]
        return self.enqueue(entry, nightly, names, label, exact)

    def discard_partial(self, job_id):
        """Cancel of a paused job: delete the partial downloads it left behind."""
        for key in self.part_keys.pop(job_id, ()):
            for path in (Path(key), Path(key + ".json")):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _job(self, job_id, entry, nightly, names, exact=False):
        """Run one download job: the chosen files of one entry and channel, through tracker's
        process(). One job per emulator at a time (a lock each); reports its state to the
        Downloads panel, and handles pause / cancel."""
        with self.locks_lock:
            lock = self.locks.setdefault(entry.id, threading.Lock())
        with lock:
            if self.flags.get(job_id):               # paused / cancelled while queued
                self.bridge.job_state.emit(job_id, "paused" if self.flags[job_id] == "pause" else "cancelled", "")
                return
            self.bridge.job_state.emit(job_id, "running", "")
            root, status, err = self.cfg.root, "failed", ""
            busy = False                         # another copy has the collection: not the source's fault
            try:
                if root is None:
                    raise RuntimeError("no download location set")
                cached = self.store.get(entry.id, nightly)
                rel = cached and cached["rel"]
                stale = not rel or time.time() - cached["fetched"] > FRESH_FOR_DOWNLOAD
                if not rel or (stale and not exact) or names is None:
                    rel, err = self.fetch_now(entry, nightly)
                    self.bridge.release_ready.emit(entry.id, nightly)
                    if rel is None:
                        raise RuntimeError(err)
                if names in (ALL_FILES, ALL_WITH_EXTRAS) and nightly:
                    # Many projects have no separate development builds: the "nightly" channel is
                    # then just the newest release - the stable one. Don't keep it twice.
                    st = self.store.get(entry.id, False)
                    stable_rel = (st or {}).get("rel")
                    if stable_rel is None or time.time() - st["fetched"] > FRESH_FOR_DOWNLOAD:
                        stable_rel, _ = self.fetch_now(entry, False)
                    if stable_rel is not None and stable_rel.key == rel.key:
                        print(f"  {entry.name}: the newest {entry.nightly_label} release is the stable one "
                              f"({rel.version}) - nothing extra to download")
                        names = set()
                if names in (ALL_FILES, ALL_WITH_EXTRAS):   # every build (worked out after the check)
                    names = all_file_names(rel, set(self.cfg["show_oses"]), extras=names == ALL_WITH_EXTRAS)
                elif names is None:                    # "update": whatever replaces old files
                    names = outdated_names(entry, rel, channel_records(entry, root, nightly), nightly)
                elif exact:
                    names = {n for n in names if any(a.name == n for a in rel.assets)}
                else:                                  # files picked from a possibly older listing
                    names = {n for n in names if any(a.name == n for a in rel.assets)} or \
                        self._remap(entry, rel, names, nightly)
                if not names:
                    status = "up to date"
                else:
                    print(f"\n== {entry.name}: {'unpacking' if exact else 'downloading'} {len(names)} file(s) ==")
                    # (files you already have that are current are skipped by process())
                    with T.COLLECTION_LOCK.hold(root):      # T.FolderBusy if the command line is busy here
                        status = T.process(entry.cfg, entry.base(root), T.ALL_OSES, T.LINUX_FORMATS,
                                           nightly, False, False, rel=rel, only=set(names),
                                           progress_cls=make_progress_cls(self.bridge, job_id, self))
                    if exact and status == "up to date":
                        status = "unpacked"
            except Exception as e:
                err, busy = str(e), isinstance(e, T.FolderBusy)
                print(f"  !! {entry.name} failed: {err}")
                T.LOG.error(f"{entry.name}: {err}")
            flag = self.flags.get(job_id)
            if flag:                                 # stopped by you, not the source's fault
                status, err = ("paused" if flag == "pause" else "cancelled"), ""
                if flag == "cancel":
                    self.discard_partial(job_id)
            elif root and not busy:
                with self.status_lock:
                    T.record_status(root, entry.cfg, nightly, status, err)
            self.bridge.job_state.emit(job_id, status, err)
            self.bridge.entry_changed.emit(entry.id)

    @staticmethod
    def _remap(entry, rel, names, nightly):
        """A file picked from an older listing: take the new file in the same slot / CPU."""
        out = set()
        for n in names:
            fake = T.Asset(n, "", T.detect_os(n, entry.cfg.get("default_os")) or "Other")
            slot = T.file_group(T.asset_rel_path(entry.cfg, fake, nightly), fake.os)
            for a in rel.assets:
                if T.file_group(T.asset_rel_path(entry.cfg, a, nightly), a.os) == slot \
                        and T.detect_cpu(a.name) == T.detect_cpu(n):
                    out.add(a.name)
                    break
        return out

    # -- verify / token --
    def verify(self, kind):
        """Check one tab's downloaded and archived files against their checksums (kind:
        "emulator", "launcher" or "tool"), in the background."""
        def run():
            root = self.cfg.root
            ok = False
            try:
                ok = T.verify_all(root, [kind])
            except Exception as e:
                print(f"!! verify failed: {e}")
            self.bridge.verify_done.emit(kind, ok)
        self.fetch_pool.submit(run)

    def check_app_update(self, repo):
        def run():
            try:
                with contextlib_quiet():
                    info = T.get_json(f"https://api.github.com/repos/{repo}/releases/latest")
                self.bridge.app_update.emit(str(info.get("tag_name", "")), str(info.get("html_url", "")), "")
            except Exception as e:
                self.bridge.app_update.emit("", "", str(e))
        self.fetch_pool.submit(run)

    def fetch_definitions(self, repo):
        def run():
            try:
                raw = _get(f"https://raw.githubusercontent.com/{repo}/main/definitions/emulators.json", 4_000_000)
                self.bridge.definitions.emit(json.loads(raw), "")
            except Exception as e:
                self.bridge.definitions.emit(None, str(e))
        self.fetch_pool.submit(run)

    def check_token(self):
        def run():
            ok, msg = T.check_github_token()
            self.bridge.token_checked.emit(ok, msg)
        self.fetch_pool.submit(run)

    # -- icons --
    def icon(self, entry):
        """The icon's bytes, or None - then it is fetched in the background and arrives
        later through bridge.icon_ready. Order: your own file in the settings folder's
        icons/ (always wins), the cache, then a download (the entry's "icon" link first,
        else Flathub / a Forgejo repository's own picture / the site's favicon; never the
        owner's profile picture). Nothing found, or an "icon" of "": the letter tile is shown."""
        fname = re.sub(r"[^\w.-]", "_", entry.id) + ".png"
        own = own_icon_path(entry)
        if own.exists():
            try:
                return own.read_bytes()
            except OSError:
                pass
        want = entry.cfg.get("icon")
        if want == "":
            return None
        path = ICON_DIR / fname
        miss, src = path.with_suffix(".none"), path.with_suffix(".src")
        # what the cached file was made from. "auto2": the sources _icon_urls tries now (icons
        # cached as "auto" may be an owner's profile picture, which is no longer used)
        tag = want or "auto2"
        try:
            cached_tag = src.read_text(encoding="utf-8").strip() if src.exists() else "auto"
        except OSError:
            cached_tag = "auto"
        if cached_tag == tag:
            if path.exists():
                try:
                    return path.read_bytes()
                except OSError:
                    pass
            # (a "no icon" marker without a .src file is from an older version, which also
            # wrote one after network errors - try those again)
            if miss.exists() and src.exists() and time.time() - miss.stat().st_mtime < 7 * 86400:
                return None
        self.icon_pool.submit(self._icon, entry, path, miss, src, tag)
        return None

    def _icon(self, entry, path, miss, src, tag):
        """Download an entry's icon (trying each possible source in turn), save it in the icon
        cache and send it to its card. A source that has no icon is remembered for a week."""
        data, transient = b"", False
        for url in self._icon_urls(entry.cfg):
            try:
                data = _get(url() if callable(url) else url, 4_000_000, plain_ua=True)
            except urllib.error.HTTPError:
                data = b""                       # e.g. 404: there really is nothing there
            except Exception:
                data, transient = b"", True      # offline / timeout: try again next start
            if data and not QImage.fromData(data).isNull():
                break
            data = b""
        try:
            ICON_DIR.mkdir(parents=True, exist_ok=True)
            if data:
                path.write_bytes(data)
                miss.unlink(missing_ok=True)
                src.write_text(tag, encoding="utf-8")
                self.bridge.icon_ready.emit(entry.id, data)
            elif not transient:
                path.unlink(missing_ok=True)
                miss.touch()
                src.write_text(tag, encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _icon_urls(cfg):
        """Where an entry's icon may come from, best first: its own "icon" link, else Flathub,
        a Forgejo repository's own picture, or the website's favicon. Not the GitHub / Forgejo
        owner's profile picture: that's a person or organisation, often not the project. Some
        are functions, called only when needed (they cost a request)."""
        if cfg.get("icon"):
            return [cfg["icon"]]
        urls = []
        if cfg.get("flathub"):
            def flathub(app=cfg["flathub"]):
                info = json.loads(_get(f"https://flathub.org/api/v2/appstream/{app}", 2_000_000))
                return info.get("icon") or ""
            urls.append(flathub)
        repo = cfg.get("repo") or (cfg.get("repos") or [""])[0]
        if cfg.get("source") == "forgejo":
            def forgejo(host=cfg["host"].rstrip("/"), repo=repo):
                info = json.loads(_get(f"{host}/api/v1/repos/{repo}", 2_000_000))
                return info.get("avatar_url") or ""        # the repository's picture, if it has one
            urls.append(forgejo)
        elif cfg.get("source") not in ("static", "sourceforge", "github", "nightly_link"):
            page = T.release_page(cfg)
            if page:
                u = urllib.parse.urlsplit(page)
                urls.append(f"{u.scheme}://{u.netloc}/favicon.ico")
        return urls


def contextlib_quiet():
    """Hide tracker's "GET ..." lines for background checks."""
    import contextlib
    import io
    return contextlib.redirect_stdout(io.StringIO())


def _get(url, limit, plain_ua=False):
    """Download up to `limit` bytes (https only). plain_ua: identify as a script rather
    than a browser - some forges answer browser user agents with a bot-check page."""
    if not url.startswith("https://"):
        raise ValueError("https only")
    req = urllib.request.Request(url, headers={"User-Agent": T.PLAIN_UA if plain_ua else T.UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read(limit)


# --------------------------------------------------------------------------
# Colours (themes)
# --------------------------------------------------------------------------
# Every colour the app uses has a name here. A theme gives the main ones; the rest (darker
# borders, hover shades, muted text...) are worked out from those by build_theme().
#   body: window background     panel: cards and sections   shell: status bar, scroll bars
#   edge: borders               ink: text                   dpad: dark buttons
#   purple: accent (tabs, headings, selection)              lav: unselected tabs
#   field: text boxes           red / yellow / blue / green: face buttons and badges
#   on_yellow: text on yellow   bottom_accent: the Downloads / Activity log tabs
SNES = {"body": "#d4d4db", "panel": "#e4e4ea", "shell": "#b8b8c2", "edge": "#8a8a96",
        "ink": "#2c2c35", "dpad": "#3d3d47", "purple": "#5a4fa6", "lav": "#b6b1e4",
        "red": "#cf3030", "yellow": "#efb425", "blue": "#2f5fb5", "green": "#2e9a4c",
        "field": "#f3f3f6",
        # worked out by hand for the original look
        "muted": "#5d5d6a", "tab_hover": "#cbc7ef", "btn_text": "#ececf2", "btn_border": "#22222a",
        "btn_hover": "#50505c", "disabled_bg": "#a4a4ae", "disabled_text": "#dcdce2",
        "red_dark": "#8a1c1c", "red_hover": "#e04040", "yellow_dark": "#a77808", "yellow_hover": "#f7c64a",
        "blue_dark": "#1c3a73", "blue_hover": "#3e70c9", "green_dark": "#1b6131", "green_hover": "#39ad5b",
        "card_body": "#d9d9e0", "row_line": "#c3c3cc", "placeholder": "#6e6e7a"}
# Colour schemes inspired by classic consoles (colours only: no logos or fonts of theirs).
THEMES = {
    "snes": ("Super Nintendo", SNES),
    "nes": ("NES", dict(
        body="#c9c7c2", panel="#dcdad6", shell="#a8a6a1", edge="#5c5b58", ink="#1e1e1f", dpad="#262627",
        purple="#b81f2a", lav="#dcb3b5", field="#f5f4f2",
        red="#c8202a", yellow="#e2b324", blue="#3a5bb3", green="#36964a")),
    "n64": ("Nintendo 64", dict(
        body="#c7c7cb", panel="#dbdbde", shell="#a6a6ac", edge="#76767e", ink="#24242a", dpad="#38383f",
        purple="#2350b8", lav="#b4c3ea", field="#f2f2f4",
        red="#d42a2a", yellow="#f4c21e", blue="#2a5bd7", green="#2f9e44")),
    "gamecube": ("GameCube", dict(
        body="#3a3474", panel="#4a4390", shell="#29245a", edge="#17143a", ink="#eeedfb", dpad="#1d1946",
        purple="#8b80e6", lav="#5a52a8", field="#2a2560",
        red="#d8342c", yellow="#f2c230", blue="#6f68c9", green="#22a85a", on_yellow="#2a2540")),
    "switch": ("Switch", dict(
        body="#2a2c2f", panel="#35383c", shell="#1e2023", edge="#4e5258", ink="#ededee", dpad="#17181a",
        purple="#0aa3d6", lav="#3e4146", field="#1b1c1f",
        red="#ff3c28", yellow="#f2c12e", blue="#0a9fd0", green="#3fae4f", on_yellow="#1b1c1f",
        bottom_accent="#ff3c28")),
    "genesis": ("Genesis", dict(
        body="#1e1e21", panel="#2b2b2f", shell="#141416", edge="#4a4a52", ink="#e8e8ea", dpad="#0c0c0d",
        purple="#d4232b", lav="#3b3b41", field="#121214",
        red="#d4232b", yellow="#e8b923", blue="#2c6fd1", green="#3fae4f", on_yellow="#1e1e21")),
    "playstation": ("PlayStation", dict(
        body="#d0cfcb", panel="#e3e2de", shell="#b2b1ac", edge="#86857f", ink="#2a2a2c", dpad="#4a4a4e",
        purple="#4b4f96", lav="#c3c5e0", field="#f5f5f3",
        red="#e0525a", yellow="#d36fb4", blue="#5f86d3", green="#36ad86", on_yellow="#ffffff")),
    "xbox": ("Xbox", dict(
        body="#141714", panel="#1d221d", shell="#0d0f0d", edge="#3c4a3b", ink="#e3eee2", dpad="#090a09",
        purple="#4f9a2a", lav="#2b392a", field="#0e110e",
        red="#e03a3a", yellow="#f2c12e", blue="#2f6fd6", green="#5dbb46", on_yellow="#141714")),
    "atari": ("Atari 2600", dict(
        body="#1d1b19", panel="#29251f", shell="#121110", edge="#5b4a38", ink="#f0e7da", dpad="#0c0b0a",
        purple="#9a6330", lav="#3b3229", field="#14120f",
        red="#d0312d", yellow="#e8862a", blue="#3d6fb0", green="#5c9a3c", on_yellow="#1d1b19")),
}
DEFAULT_THEME = "snes"


def _rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def mix(a, b, t):
    """Colour a blended with b; t is b's share (0..1)."""
    return "#" + "".join(f"{round(x * (1 - t) + y * t):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def build_theme(base):
    """A full colour set from a theme's main colours: missing ones are derived."""
    c = dict(base)
    d = {"muted": mix(c["ink"], c["body"], 0.42), "tab_hover": mix(c["lav"], c["purple"], 0.3),
         "btn_text": "#ececf2", "btn_border": mix(c["dpad"], "#000000", 0.5),
         "btn_hover": mix(c["dpad"], "#ffffff", 0.15), "disabled_bg": mix(c["body"], c["edge"], 0.5),
         "disabled_text": mix(c["body"], c["ink"], 0.25), "card_body": mix(c["panel"], c["shell"], 0.35),
         "row_line": mix(c["panel"], c["edge"], 0.45), "placeholder": mix(c["ink"], c["field"], 0.45),
         "log_bg": "#26262e", "log_text": "#c9f2c9", "on_yellow": c["ink"]}
    for k in ("red", "yellow", "blue", "green"):
        d[f"{k}_dark"] = mix(c[k], "#000000", 0.4)
        d[f"{k}_hover"] = mix(c[k], "#ffffff", 0.18)
    for k, v in d.items():
        c.setdefault(k, v)
    c.setdefault("bottom_accent", c["purple"])
    c.setdefault("bottom_hover", mix(c["lav"], c["bottom_accent"], 0.3) if "bottom_accent" in base
                 else c["tab_hover"])
    return c


C = {}               # the current theme's colours (filled by apply_theme)
CURRENT_THEME = DEFAULT_THEME
OS_COLORS = {}       # badge colour per operating system
FACE_COLORS = []     # letter-tile colours for emulators without an icon


def apply_theme(key):
    """Switch every colour to theme `key` (unknown names fall back to the default). Must run
    before the window is built: widgets take their colours when they're created."""
    global CURRENT_THEME
    key = key if key in THEMES else DEFAULT_THEME
    CURRENT_THEME = key
    C.clear()
    C.update(build_theme(THEMES[key][1]))
    OS_COLORS.clear()
    OS_COLORS.update({"Windows": C["blue"], "Linux": C["yellow"], "macOS": C["purple"],
                      "Android": C["green"], "iOS": C["red"], "Other": C["edge"]})
    FACE_COLORS[:] = [C["red"], C["yellow"], C["blue"], C["green"], C["purple"]]
    return key


apply_theme(DEFAULT_THEME)


def pick_font():
    fams = set(QFontDatabase.families())
    pixel = next((f for f in ("Press Start 2P", "VT323", "Silkscreen", "Pixelify Sans") if f in fams), None)
    mono = next((f for f in ("DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono", "Monospace") if f in fams),
                "Monospace")
    return pixel or mono, mono


def make_arrows():
    """Small arrow images for spin boxes and drop-downs (a styled QSpinBox / QComboBox
    loses Qt's default arrows, so they're drawn here). Returns {name: path}."""
    out = {}
    d = CACHE_DIR / "ui"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return out
    for name, pts in (("up", [(2, 11), (8, 4), (14, 11)]), ("down", [(2, 5), (8, 12), (14, 5)])):
        for state, col in (("", C["ink"]), ("_off", C["edge"])):
            img = QImage(16, 16, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawPolygon([QPointF(x, y) for x, y in pts])
            p.end()
            path = d / f"{name}{state}_{CURRENT_THEME}.png"     # per theme: Qt caches by name
            img.save(str(path))
            out[name + state] = path.as_posix()
    return out


def stylesheet(head, body):
    """The app's Qt stylesheet for the current theme's colours (C): how every kind of widget looks.
    head / body are the font families for titles and for everything else."""
    c = C
    a = make_arrows()
    arrows = ""
    if a:
        arrows = f"""
    QSpinBox {{ padding-right: 26px; padding-left: 8px; }}
    QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 24px;
        background: {c['shell']}; border-left: 2px solid {c['edge']}; }}
    QSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 4px;
        border-bottom: 1px solid {c['edge']}; }}
    QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 4px; }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {c['lav']}; }}
    QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{ background: {c['purple']}; }}
    QSpinBox::up-arrow {{ image: url({a['up']}); width: 10px; height: 10px; }}
    QSpinBox::down-arrow {{ image: url({a['down']}); width: 10px; height: 10px; }}
    QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off {{ image: url({a['up_off']}); }}
    QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off {{ image: url({a['down_off']}); }}
    QComboBox {{ padding-right: 28px; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 24px;
        background: {c['shell']}; border-left: 2px solid {c['edge']};
        border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
    QComboBox::drop-down:hover {{ background: {c['lav']}; }}
    QComboBox::down-arrow {{ image: url({a['down']}); width: 10px; height: 10px; }}
    """
    return f"""
    * {{ font-family: "{body}"; font-size: 10pt; color: {c['ink']}; }}
    QMainWindow, QDialog, #page, #listInner, QStackedWidget {{ background: {c['body']}; }}
    QLabel, QCheckBox, QRadioButton {{ background: transparent; }}
    #title {{ font-family: "{head}"; font-size: 15pt; font-weight: bold; }}
    #h2 {{ font-family: "{head}"; font-size: 11pt; font-weight: bold; color: {c['purple']}; }}
    #muted {{ color: {c['muted']}; font-size: 9pt; }}
    #emuName {{ font-family: "{head}"; font-size: 11pt; font-weight: bold; }}
    QTabWidget::pane {{ border: 3px solid {c['edge']}; background: {c['body']}; top: -3px; }}
    QTabBar::tab {{ background: {c['lav']}; border: 3px solid {c['purple']}; border-bottom: none;
                    padding: 7px 18px; margin-right: 5px; font-family: "{head}"; font-weight: bold;
                    border-top-left-radius: 10px; border-top-right-radius: 10px; }}
    QTabBar::tab:selected {{ background: {c['purple']}; color: white; }}
    QTabBar::tab:hover:!selected {{ background: {c['tab_hover']}; }}
    QTabWidget#bottom QTabBar::tab {{ border-color: {c['bottom_accent']}; }}
    QTabWidget#bottom QTabBar::tab:selected {{ background: {c['bottom_accent']}; }}
    QTabWidget#bottom QTabBar::tab:hover:!selected {{ background: {c['bottom_hover']}; }}
    QPushButton {{ background: {c['dpad']}; color: {c['btn_text']}; border: 2px solid {c['btn_border']};
                   border-bottom: 4px solid {c['btn_border']}; border-radius: 11px; padding: 5px 13px;
                   font-weight: bold; }}
    QPushButton:hover {{ background: {c['btn_hover']}; }}
    QPushButton:pressed {{ border-bottom-width: 2px; padding-top: 7px; }}
    QPushButton:disabled {{ background: {c['disabled_bg']}; color: {c['disabled_text']}; border-color: {c['edge']}; }}
    QPushButton[face="a"] {{ background: {c['red']}; border-color: {c['red_dark']}; color: white; }}
    QPushButton[face="a"]:hover {{ background: {c['red_hover']}; }}
    QPushButton[face="b"] {{ background: {c['yellow']}; border-color: {c['yellow_dark']}; color: {c['on_yellow']}; }}
    QPushButton[face="b"]:hover {{ background: {c['yellow_hover']}; }}
    QPushButton[face="x"] {{ background: {c['blue']}; border-color: {c['blue_dark']}; color: white; }}
    QPushButton[face="x"]:hover {{ background: {c['blue_hover']}; }}
    QPushButton[face="y"] {{ background: {c['green']}; border-color: {c['green_dark']}; color: white; }}
    QPushButton[face="y"]:hover {{ background: {c['green_hover']}; }}
    QPushButton[flat="true"] {{ background: {c['shell']}; color: {c['ink']}; border-color: {c['edge']}; }}
    QPushButton[flat="true"]:hover {{ background: {c['lav']}; }}
    QPushButton[small="true"] {{ padding: 2px 10px; font-size: 9pt; border-radius: 8px;
                                border-bottom-width: 3px; }}
    QPushButton[small="true"]:pressed {{ border-bottom-width: 1px; padding-top: 4px; }}
    QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTableWidget, QTextBrowser {{
        background: {c['field']}; border: 2px solid {c['edge']}; border-radius: 6px; padding: 4px;
        selection-background-color: {c['purple']}; selection-color: white; }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {c['purple']}; }}
    QComboBox QAbstractItemView {{ background: {c['field']}; selection-background-color: {c['purple']}; }}
    QPlainTextEdit#log {{ font-family: "{body}"; font-size: 9pt; background: {c['log_bg']}; color: {c['log_text']};
                          border-color: {c['dpad']}; }}
    QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px; border: 2px solid {c['ink']};
                          background: {c['field']}; }}
    QRadioButton::indicator {{ border-radius: 9px; }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {c['purple']}; }}
    #card {{ background: {c['panel']}; border: 3px solid {c['shell']}; border-radius: 14px; }}
    #card[open="true"] {{ border-color: {c['purple']}; }}
    #cardBody {{ background: {c['card_body']}; border-top: 2px dashed {c['edge']};
                 border-bottom-left-radius: 11px; border-bottom-right-radius: 11px; }}
    #assetRow {{ background: transparent; border-bottom: 1px solid {c['row_line']}; }}
    #section {{ background: {c['panel']}; border: 3px solid {c['shell']}; border-radius: 14px; }}
    #jobRow {{ background: {c['panel']}; border: 2px solid {c['shell']}; border-radius: 8px; }}
    QProgressBar {{ border: 2px solid {c['ink']}; border-radius: 3px; background: {c['field']};
                    min-height: 14px; max-height: 14px; text-align: center; font-size: 8pt; }}
    QProgressBar::chunk {{ background: {c['green']}; width: 7px; margin: 1px; }}
    QScrollBar:vertical {{ background: {c['shell']}; width: 14px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {c['purple']}; min-height: 30px; border-radius: 4px; margin: 2px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background: {c['shell']}; height: 14px; }}
    QScrollBar::handle:horizontal {{ background: {c['purple']}; min-width: 30px; border-radius: 4px; margin: 2px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QSplitter::handle {{ background: {c['shell']}; height: 6px; }}
    QStatusBar {{ background: {c['shell']}; border-top: 3px solid {c['edge']}; }}
    QToolTip {{ background: {c['dpad']}; color: {c['btn_text']}; border: 2px solid {c['purple']}; padding: 4px; }}
    QHeaderView::section {{ background: {c['shell']}; border: none; padding: 4px; font-weight: bold; }}
    """ + arrows


def light_palette():
    """The app's light colours as a full palette. The stylesheet only styles the app's own
    widgets; anything else (e.g. KDE's or Qt's file dialog, which run inside the app) would
    otherwise take its backgrounds from the system colour scheme, and a dark scheme gives
    dark text on black."""
    from PySide6.QtGui import QPalette
    c, R = C, QPalette.ColorRole
    pal = QPalette()
    for role, col in ((R.Window, c["body"]), (R.WindowText, c["ink"]), (R.Base, c["field"]),
                      (R.AlternateBase, c["panel"]), (R.Text, c["ink"]), (R.Button, c["shell"]),
                      (R.ButtonText, c["ink"]), (R.Highlight, c["purple"]), (R.HighlightedText, "#ffffff"),
                      (R.ToolTipBase, c["dpad"]), (R.ToolTipText, c["btn_text"]), (R.PlaceholderText, c["placeholder"]),
                      (R.Link, c["blue"]), (R.BrightText, "#ffffff"), (R.Light, "#ffffff"),
                      (R.Midlight, c["panel"]), (R.Mid, c["edge"]), (R.Dark, c["edge"]), (R.Shadow, c["dpad"])):
        pal.setColor(role, QColor(col))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["edge"]))
    return pal


def face(btn, which):
    btn.setProperty("face", which)
    return btn


def small(btn):
    """A compact button for rows inside a card."""
    btn.setProperty("small", "true")
    return btn


def flat(btn):
    btn.setProperty("flat", "true")
    return btn


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def chip(text, color, fg="white"):
    lab = QLabel(text)
    lab.setStyleSheet(f"background:{color}; color:{fg}; border-radius:8px; padding:2px 8px;"
                      f" font-weight:bold; font-size:8pt;")
    lab.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return lab


def letter_icon(name, size=44):
    """A round coloured tile with the entry's first letter - used until (or instead of) a
    downloaded icon. The colour is picked from the name, so it stays the same."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    color = QColor(FACE_COLORS[sum(map(ord, name)) % len(FACE_COLORS)])
    p.setBrush(color)
    p.setPen(QPen(color.darker(150), 3))
    p.drawEllipse(QRectF(2, 2, size - 4, size - 4))
    p.setPen(QColor("white") if color != QColor(C["yellow"]) else QColor(C["on_yellow"]))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(int(size * 0.42))
    p.setFont(f)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name[:1] or "?").upper())
    p.end()
    return pm


def largest_frame(data):
    """The image in `data`; for .ico files with several sizes, the largest one."""
    from PySide6.QtCore import QBuffer, QByteArray
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QBuffer.ReadOnly)
    reader = QImageReader(buf)
    best = QImage()
    for i in range(max(1, reader.imageCount())):
        if i:
            reader.jumpToImage(i)
        img = reader.read()
        if not img.isNull() and img.width() * img.height() > best.width() * best.height():
            best = img
    return best if not best.isNull() else QImage.fromData(data)


# Your own icons (right-click an entry > Use my own icon...). Cards show icons at 44 x 44
# (88 x 88 pixels on a high-resolution screen), so a square image of OWN_ICON_SIZE is plenty;
# below OWN_ICON_MIN it looks blurry on such screens. The app saves them square, as PNG, at
# most OWN_ICON_SIZE, in <settings folder>/icons/<kind>_<key>.png.
OWN_ICON_SIZE, OWN_ICON_MIN = 256, 88
OWN_ICON_HELP = (f"A square image works best: {OWN_ICON_SIZE} x {OWN_ICON_SIZE} pixels is ideal, "
                 f"at least {OWN_ICON_MIN} x {OWN_ICON_MIN}. PNG with a transparent background looks "
                 f"best; JPG, ICO, BMP, GIF and WebP work too. Other shapes get transparent edges.")


def own_icon_path(entry):
    """Where an entry's own icon is kept (it always wins over downloaded ones)."""
    return USER_ICON_DIR / (re.sub(r"[^\w.-]", "_", entry.id) + ".png")


def image_patterns():
    """File patterns for the image types this Qt build can read (bundled builds may have fewer)."""
    have = {bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()}
    return [f"*.{ext}" for ext in ("png", "jpg", "jpeg", "ico", "bmp", "gif", "webp", "svg") if ext in have]


def make_own_icon(data):
    """Image data -> (PNG bytes, square, at most OWN_ICON_SIZE; too_small). Raises ValueError
    if it isn't an image Qt can read."""
    img = largest_frame(data)
    if img.isNull():
        raise ValueError("it isn't an image Emu Tracker can read")
    too_small = min(img.width(), img.height()) < OWN_ICON_MIN
    if max(img.width(), img.height()) > OWN_ICON_SIZE:
        img = img.scaled(OWN_ICON_SIZE, OWN_ICON_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    side = max(img.width(), img.height())
    out = QImage(side, side, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
    p.end()
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    raw = QByteArray()
    buf = QBuffer(raw)
    buf.open(QIODevice.WriteOnly)
    out.save(buf, "PNG")
    buf.close()
    return bytes(raw), too_small


def scaled_icon(data, size=44):
    """An icon's image data as a square pixmap of the given size, centred and smoothly scaled
    (None if the data isn't an image)."""
    img = largest_frame(data)
    if img.isNull():
        return None
    pm = QPixmap.fromImage(img).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.drawPixmap((size - pm.width()) // 2, (size - pm.height()) // 2, pm)
    p.end()
    return out


TITLE_FONT = "assets/fonts/RussoOne-Regular.ttf"   # SIL Open Font License, see assets/fonts/OFL.txt


def load_title_font(fallback):
    """The banner title's font (Russo One, bundled), or `fallback` if it can't be loaded."""
    path = resource("fonts/RussoOne-Regular.ttf")
    if path:
        families = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(path)))
        if families:
            f = QFont(families[0])
            f.setItalic(True)                    # slanted, like the lettering on the console
            return f
    f = QFont(fallback)
    f.setBold(True)
    return f


TRIVIA_EVERY = 10_000                               # ms between trivia facts in the banner


def load_trivia():
    """Facts from assets/trivia.txt (one per line; # lines are comments), shuffled."""
    import random
    path = resource("trivia.txt")
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path else []
    except OSError:
        lines = []
    facts = [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]
    random.shuffle(facts)
    return facts


class Banner(QWidget):
    """Top strip: the logo, the title and (optionally) retro trivia that changes every
    10 seconds. Click the trivia for the next fact; hovering pauses it."""

    def __init__(self, head_font, show_trivia=True):
        super().__init__()
        self.head_font = head_font
        self.title_font = load_title_font(head_font)
        self.setFixedHeight(78)
        path = resource("emutracker.png")
        self.logo = QPixmap(str(path)) if path else QPixmap()
        self.facts, self.index, self.alpha = load_trivia(), 0, 1.0
        self.trivia_rect = QRectF()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.next_fact)
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(350)
        self.fade.valueChanged.connect(self._fade_step)
        self.fade.finished.connect(self._fade_done)
        self._fading_out = False
        self.setMouseTracking(True)
        self.set_trivia(show_trivia)

    # -- trivia --
    def set_trivia(self, on):
        self.show_trivia = bool(on) and bool(self.facts)
        if self.show_trivia:
            self.timer.start(TRIVIA_EVERY)
        else:
            self.timer.stop()
        self.update()

    def next_fact(self):
        if not self.show_trivia or self.fade.state() == QVariantAnimation.Running:
            return
        self._fading_out = True
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.0)
        self.fade.start()

    def _fade_step(self, value):
        self.alpha = float(value)
        self.update()

    def _fade_done(self):
        if self._fading_out:                     # swap the text, then fade back in
            self._fading_out = False
            self.index = (self.index + 1) % len(self.facts)
            if self.index == 0:                  # all shown: a new order, no repeats until then
                import random
                random.shuffle(self.facts)
            self.fade.setStartValue(0.0)
            self.fade.setEndValue(1.0)
            self.fade.start()

    def mousePressEvent(self, ev):
        if self.show_trivia and self.trivia_rect.contains(ev.position()):
            self.timer.start(TRIVIA_EVERY)       # a full 10 s for the fact you skipped to
            self.next_fact()

    def mouseMoveEvent(self, ev):
        over = self.show_trivia and self.trivia_rect.contains(ev.position())
        self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
        self.setToolTip("Click for another fact" if over else "")

    def enterEvent(self, ev):
        if self.show_trivia:
            self.timer.stop()                    # pause while you read
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        if self.show_trivia:
            self.timer.start(TRIVIA_EVERY)
        super().leaveEvent(ev)

    def paintEvent(self, _):
        """Draw the banner: logo, EMU TRACKER title, subtitle and (if on) the trivia line."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor(C["shell"]))
        p.fillRect(0, h - 5, w, 5, QColor(C["edge"]))
        x = 18
        if not self.logo.isNull():
            side = h - 18
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(16, 6, side, side).toRect(),
                         self.logo.scaled(side * 2, side * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            x = 16 + side + 14
        f = QFont(self.title_font)
        f.setPixelSize(30)
        p.setFont(f)
        p.setPen(QColor(C["ink"]))
        p.drawText(QRectF(x, 0, w, h - 18), Qt.AlignVCenter | Qt.AlignLeft, "EMU TRACKER")
        title_end = x + p.fontMetrics().horizontalAdvance("EMU TRACKER")
        f = QFont(self.head_font)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(C["muted"]))
        p.drawText(QRectF(x + 2, 46, w, 22), Qt.AlignLeft, "SUPER EMULATOR DOWNLOAD SYSTEM")
        sub_end = x + 2 + p.fontMetrics().horizontalAdvance("SUPER EMULATOR DOWNLOAD SYSTEM")

        # trivia, right of the title
        left, right = max(title_end, sub_end) + 34, w - 22
        self.trivia_rect = QRectF()
        if self.show_trivia and right - left >= 260:
            self.trivia_rect = QRectF(left - 14, 6, right - left + 14, h - 16)
            p.setPen(QPen(QColor(C["edge"]), 2))
            p.drawLine(int(left - 14), 14, int(left - 14), h - 18)
            head = QColor(C["purple"])
            head.setAlphaF(self.alpha)
            f = QFont(self.title_font)
            f.setPixelSize(11)
            p.setFont(f)
            p.setPen(head)
            p.drawText(QRectF(left, 9, right - left, 16), Qt.AlignLeft | Qt.AlignVCenter, "DID YOU KNOW?")
            ink = QColor(C["ink"])
            ink.setAlphaF(self.alpha)
            f = QFont(self.head_font)
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(ink)
            p.drawText(QRectF(left, 27, right - left, h - 35), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                       self.facts[self.index])
        p.end()


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


# --------------------------------------------------------------------------
# One emulator card on the landing page
# --------------------------------------------------------------------------
CHANNEL_MODES = ["stable", "nightly", "both"]      # the card's Stable / Nightly / Both choices


class Card(QFrame):
    """One emulator, launcher or tool on its page. The header shows its icon,
    name, badges (HAVE / NEW / FAILING...), channel choice and buttons; clicking it opens the body,
    which lists every file of the latest release with Download / Update buttons."""
    def __init__(self, app, entry):
        super().__init__()
        self.app, self.entry = app, entry
        self.setObjectName("card")
        self.open = False
        self.icon_pm = letter_icon(entry.name)
        self.outdated = set()
        self.installed = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QWidget()
        head.setCursor(Qt.PointingHandCursor)
        head.mousePressEvent = lambda ev: self.toggle() if ev.button() == Qt.LeftButton else None
        head.setContextMenuPolicy(Qt.CustomContextMenu)
        head.customContextMenuRequested.connect(lambda pos, w=head: self.icon_menu(w.mapToGlobal(pos)))
        hl = QHBoxLayout(head)
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(10)
        self.arrow = QLabel("▶")
        self.arrow.setFixedWidth(14)
        self.star = QPushButton()
        self.star.setFixedSize(34, 34)
        self.star.setCursor(Qt.PointingHandCursor)
        self.star.clicked.connect(lambda: self.app.toggle_favorite(self.entry))
        self.icon = QLabel()
        self.icon.setFixedSize(44, 44)
        self.icon.setPixmap(self.icon_pm)
        self.icon.setToolTip("Right-click to use your own icon")
        names = QVBoxLayout()
        names.setSpacing(1)
        self.name_lab = QLabel(entry.name)
        self.name_lab.setObjectName("emuName")
        self.sub_lab = QLabel(entry.subtitle)
        self.sub_lab.setObjectName("muted")
        self.sub_lab.setToolTip(entry.subtitle)
        self.sub_lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        names.addWidget(self.name_lab)
        names.addWidget(self.sub_lab)
        self.badges = QHBoxLayout()
        self.badges.setSpacing(5)
        self.badges.setAlignment(Qt.AlignVCenter)

        self.channel = QComboBox()
        self.channel.addItems(["Stable", entry.nightly_label.capitalize(), "Both"])
        self.channel.setToolTip("Stable releases, development / pre-release builds, or both\n"
                                "(both: each is listed, downloaded and updated separately)")
        self.channel.setVisible(entry.nightly_ok)
        self.channel.setCurrentIndex(CHANNEL_MODES.index(self.app.cfg["channels"].get(entry.id, "stable"))
                                     if self.app.cfg["channels"].get(entry.id) in CHANNEL_MODES else 0)
        self.channel.currentIndexChanged.connect(self.channel_changed)

        self.update_btn = face(QPushButton("UPDATE"), "a")
        self.update_btn.setToolTip("Download the newer versions of the files you have")
        self.update_btn.clicked.connect(lambda: self.app.queue_update([self.entry]))
        self.update_btn.hide()
        self.folder_btn = flat(QPushButton("Folder"))
        self.folder_btn.setToolTip("Open this emulator's download folder")
        self.folder_btn.clicked.connect(self.open_folder)
        self.notes_btn = flat(QPushButton("Notes"))
        self.notes_btn.clicked.connect(self.show_notes)

        hl.addWidget(self.arrow)
        hl.addWidget(self.star)
        hl.addWidget(self.icon)
        hl.addLayout(names, 1)
        hl.addLayout(self.badges)
        hl.addWidget(self.channel)
        hl.addWidget(self.update_btn)
        self.size_lab = QLabel("")
        self.size_lab.setObjectName("muted")
        hl.addWidget(self.size_lab)
        hl.addWidget(self.folder_btn)
        hl.addWidget(self.notes_btn)
        self.hide_btn = flat(QPushButton("Hide"))
        self.hide_btn.clicked.connect(lambda: self.app.toggle_hidden(self.entry))
        hl.addWidget(self.hide_btn)
        if entry.cfg.get("custom"):
            rm = flat(QPushButton("Remove"))
            rm.setToolTip(f"Remove this custom {T.CUSTOM_WHAT[entry.kind]} from the list (downloaded files are kept)")
            rm.clicked.connect(lambda: self.app.remove_custom(self.entry))
            hl.addWidget(rm)
        outer.addWidget(head)

        self.body = QFrame()
        self.body.setObjectName("cardBody")
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(16, 8, 16, 10)
        self.body_lay.setSpacing(0)
        self.body.hide()
        outer.addWidget(self.body)

    @property
    def channels(self):
        """The channels this card follows: [False] stable, [True] nightly / pre-release, or
        [False, True] both."""
        if not self.entry.nightly_ok:
            return [False]
        mode = self.app.cfg["channels"].get(self.entry.id)
        return {"nightly": [True], "both": [False, True]}.get(mode, [False])

    @property
    def nightly(self):
        """The channel shown first (stable unless you follow only the nightly one)."""
        return self.channels == [True]

    @property
    def favorite(self):
        return self.entry.id in self.app.cfg["favorites"]

    @property
    def hidden(self):
        return self.entry.id in self.app.cfg["hidden"]

    def set_icon(self, data):
        pm = scaled_icon(data)
        if pm:
            self.icon.setPixmap(pm)
            self.real_icon = True

    def clear_icon(self):
        """Back to the letter tile (e.g. your own icon removed and no other found yet)."""
        self.real_icon = False
        self.icon_pm = letter_icon(self.entry.name)
        self.icon.setPixmap(self.icon_pm)

    def icon_menu(self, at):
        """Right-click on the entry: use your own icon, or remove it."""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.addAction("Use my own icon...", lambda: self.app.set_own_icon(self.entry))
        if own_icon_path(self.entry).exists():
            menu.addAction("Remove my own icon", lambda: self.app.remove_own_icon(self.entry))
        menu.exec(at)

    def recolor(self):
        """After a theme change: redraw what took its colours when it was made."""
        if not getattr(self, "real_icon", False):
            self.icon_pm = letter_icon(self.entry.name)
            self.icon.setPixmap(self.icon_pm)
        self.refresh()                          # badges, star, and the open body

    def fetch_missing(self):
        for ch in self.channels:
            if self.app.store.get(self.entry.id, ch) is None:
                self.app.worker.fetch(self.entry, ch)

    def toggle(self):
        self.open = not self.open
        self.arrow.setText("▼" if self.open else "▶")
        self.setProperty("open", "true" if self.open else "false")
        repolish(self)
        self.body.setVisible(self.open)
        if self.open:
            self.fetch_missing()
            self.refresh()

    def channel_changed(self, idx):
        chans = self.app.cfg["channels"]
        mode = CHANNEL_MODES[idx]
        if mode == "stable":
            chans.pop(self.entry.id, None)
        else:
            chans[self.entry.id] = mode
        self.app.cfg.save()
        self.fetch_missing()
        self.refresh()

    def set_usage(self, current, archived):
        """Show the space this emulator's folder uses (blank when nothing is downloaded)."""
        total = current + archived
        self.size_lab.setText(T.human(total) if total else "")
        self.size_lab.setToolTip(f"Space used: {T.human(total)}\nCurrent files: {T.human(current)}\n"
                                 f"Old versions (_archive): {T.human(archived)}" if total else "")

    def show_notes(self):
        """The release notes inside the app (one tab per channel), or the web page if the
        host gives no notes (download pages, SourceForge...)."""
        tabs = [(self.channel_name(ch), s["rel"]) for ch, s in self.state.items()
                if s["rel"] and s["rel"].notes]
        if tabs:
            NotesDialog(self.window(), self.entry, tabs).exec()
            return
        own = next((s["rel"].url for s in self.state.values() if s["rel"] and s["rel"].url), "")
        page = own or T.release_page(self.entry.cfg)
        if page:
            open_url(QUrl(page))

    def open_folder(self):
        root = self.app.cfg.root
        if not root:
            return
        target = self.entry.folder(root)
        open_url(QUrl.fromLocalFile(str(target if target.exists() else self.entry.base(root))))

    def channel_name(self, nightly):
        return self.entry.nightly_label.capitalize() if nightly else "Stable"

    def same_as_stable(self, nightly):
        """True if the nightly channel's newest release is just the stable one (many projects
        have no separate development builds)."""
        if not nightly:
            return False
        st, ni = (self.state.get(False) or {}).get("rel"), (self.state.get(True) or {}).get("rel")
        if st is None:
            cached = self.app.store.get(self.entry.id, False)
            st = cached and cached["rel"]
        return bool(st and ni and st.key == ni.key)

    # -- state --
    def refresh(self):
        """Work out the card's state again (latest release vs. what's on disk, per channel) and
        redraw the header: badges, star, buttons, tooltips. Also refills the body if it's open."""
        root = self.app.cfg.root
        self.state = {}
        for ch in self.channels:
            cached = self.app.store.get(self.entry.id, ch)
            rel = cached and cached["rel"]
            records = channel_records(self.entry, root, ch)
            outdated = outdated_names(self.entry, rel, records, ch) if rel and records else set()
            self.state[ch] = {"cached": cached, "rel": rel, "records": records, "outdated": outdated}
        self.installed = any(s["records"] for s in self.state.values())
        self.outdated = set().union(*(s["outdated"] for s in self.state.values()))
        both = len(self.channels) > 1

        fav = self.favorite
        self.star.setText("★" if fav else "☆")
        self.star.setToolTip("Remove from favourites" if fav else "Add to favourites (shown at the top)")
        self.star.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; font-size: 20pt; padding: 0;"
            f" color: {C['yellow'] if fav else C['edge']}; }}"
            f" QPushButton:hover {{ color: {C['yellow']}; }}")
        self.hide_btn.setText("Unhide" if self.hidden else "Hide")
        self.hide_btn.setToolTip("Show it in the list again" if self.hidden else
                                 "Hide it from the list (tick 'Show hidden' to see it again)")
        clear_layout(self.badges)
        if self.hidden:
            self.badges.addWidget(chip("HIDDEN", C["edge"]))
        if self.entry.cfg.get("custom"):
            self.badges.addWidget(chip("CUSTOM", C["purple"]))
        if both:
            self.badges.addWidget(chip(f"STABLE + {self.entry.nightly_label.upper()}", C["blue"]))
        elif self.nightly:
            self.badges.addWidget(chip(self.entry.nightly_label.upper(), C["blue"]))
        if self.app.worker.project(self.entry.id).get("archived"):
            b = chip("ARCHIVED", C["dpad"])
            b.setToolTip("The project's repository is archived (read-only): it won't get new releases.\n"
                         "The files you have still work; look for a successor if you need updates.")
            self.badges.addWidget(b)
        else:
            dates = [s["rel"].date for s in self.state.values() if s["rel"] and s["rel"].date]
            age = T.days_since(max(dates)) if dates else None
            if age is not None and age > T.INACTIVE_DAYS:
                b = chip(f"QUIET {age // 365}Y+", C["muted"])
                b.setToolTip(f"No new release since {max(dates)} (over {age // 365} years).\n"
                             "It may be finished, paused or abandoned - check the project page.")
                self.badges.addWidget(b)
        health = "\n\n".join(h for h in (self.app.health(self.entry, ch) for ch in self.channels) if h)
        if health:
            b = chip("⚠ FAILING", C["yellow"], C["on_yellow"])
            b.setToolTip(health)
            self.badges.addWidget(b)
        for ch, s in self.state.items():
            if s["records"]:
                vers = sorted({r.get("version") or "?" for r in s["records"].values()})
                prefix = f"HAVE {self.entry.nightly_label.upper()} " if both and ch else "HAVE "
                b = chip(prefix + _short(", ".join(vers), 22), C["green"])
                b.setToolTip(f"On disk ({self.channel_name(ch).lower()}): " + ", ".join(vers))
                self.badges.addWidget(b)
        for ch, s in self.state.items():
            if s["outdated"]:
                label = f"NEW {self.entry.nightly_label.upper()} " if both and ch else "NEW "
                b = chip(label + _short(s["rel"].version, 18), C["red"])
                b.setToolTip(f"Newer {self.channel_name(ch).lower()} version available: {s['rel'].version}"
                             + (f" (released {s['rel'].date})" if s['rel'].date else "") + "\n"
                             + "\n".join(sorted(s["outdated"])))
                self.badges.addWidget(b)
        if not self.installed:
            rel = next((s["rel"] for s in self.state.values() if s["rel"]), None)
            if rel:
                self.badges.addWidget(chip(_short(rel.version, 22), C["edge"]))
        self.update_btn.setVisible(bool(self.outdated))
        self.folder_btn.setEnabled(bool(root))
        page = T.release_page(self.entry.cfg)
        noted = [s["rel"] for s in self.state.values() if s["rel"] and s["rel"].notes]
        if noted:
            self.notes_btn.setToolTip("What's new in " + " / ".join(
                r.version + (f" ({r.date})" if r.date else "") for r in noted))
        else:
            self.notes_btn.setToolTip(f"Release notes / downloads page\n{page}" if page else "No release page known")
        self.notes_btn.setEnabled(bool(noted or page))
        if self.open:
            self.fill_body()

    def fill_body(self):
        """Fill the open card: one section per followed channel (stable / nightly)."""
        clear_layout(self.body_lay)
        both = len(self.channels) > 1
        for i, ch in enumerate(self.channels):
            if both:
                if i:
                    self.body_lay.addSpacing(12)
                head = QLabel(self.channel_name(ch).upper())
                head.setObjectName("h2")
                self.body_lay.addWidget(head)
                self.body_lay.addSpacing(4)
                if self.same_as_stable(ch):
                    note = QLabel(f"The newest {self.entry.nightly_label} release is the stable one "
                                  f"({_esc(self.state[ch]['rel'].version)}) - this project has no separate "
                                  f"development builds right now, so there's nothing extra to get.")
                    note.setObjectName("muted")
                    note.setWordWrap(True)
                    self.body_lay.addWidget(note)
                    continue
            self.fill_channel(ch)

    def fill_channel(self, nightly):
        """One channel's part of the open card: the release version, "Get for this PC", and every
        file grouped by operating system, each with its state (have / new / download)."""
        s = self.state[nightly]
        cached, rel, records, outdated = s["cached"], s["rel"], s["records"], s["outdated"]
        root = self.app.cfg.root
        if (self.entry.id, nightly) in self.app.worker.fetching or cached is None:
            self.body_lay.addWidget(QLabel("Checking the latest release..."))
            return
        if not rel:
            lab = QLabel(f"Couldn't get the latest release:\n{cached.get('error') or 'unknown error'}")
            lab.setWordWrap(True)
            lab.setStyleSheet(f"color:{C['red']}; font-weight:bold;")
            self.body_lay.addWidget(lab)
            retry = face(QPushButton("Try again"), "x")
            retry.clicked.connect(lambda: (self.app.worker.fetch(self.entry, nightly), self.refresh()))
            row = QHBoxLayout()
            row.addWidget(retry)
            row.addStretch()
            self.body_lay.addLayout(row)
            return
        top = QHBoxLayout()
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(cached["fetched"]))
        info = QLabel(f"Latest: <b>{_esc(rel.version)}</b>   <span style='color:{C['muted']}'>checked {when}</span>")
        top.addWidget(info, 1)
        files, size, _ = self.app.download_estimate(self.entry, nightly, rel, records)
        get_all = small(face(QPushButton("Download all"), "y"))
        mode = self.app.cfg.get("collection", "normal")
        what = {"normal": "Every build for the operating systems shown in Settings - no extra files.",
                "hoard_lite": "Data hoard lite: every stable and nightly build for the operating systems "
                              "shown in Settings - no extra files.",
                "hoard": "Data hoard: every stable and nightly build for the operating systems shown in "
                         "Settings, plus extra files."}[mode]
        with_nightly = mode != "normal" and self.entry.nightly_ok and not nightly
        if files or with_nightly:                # (nightly builds may be missing even if this is complete)
            this = (f"{files} file(s) to download in this release" + (f", about {T.human(size)}" if size else "")
                    if files else "This release is complete")
            get_all.setToolTip(f"{what}\n{this}" + ("; the nightly builds are checked too." if with_nightly else "."))
            get_all.clicked.connect(lambda: self.app.download_all([self.entry], confirm=False,
                                                                  channels=None if mode != "normal" else [nightly]))
        else:
            get_all.setEnabled(False)
            get_all.setToolTip("You have every build for the operating systems shown in Settings.")
        top.addWidget(get_all)
        top.addSpacing(6)
        refresh = small(flat(QPushButton("Re-check")))
        refresh.clicked.connect(lambda: (self.app.worker.fetch(self.entry, nightly), self.refresh()))
        top.addWidget(refresh)
        self.body_lay.addLayout(top)
        self.body_lay.addSpacing(6)

        # one click: the build that fits this computer
        best = best_for_this_pc(rel)
        pc = QHBoxLayout()
        where = f"{linux_distro()[0] if HOST_OS == 'Linux' else HOST_OS} {HOST_CPU}"
        if best is None:
            other = sorted({T.linux_format(a.name) for a in rel.assets if a.os == HOST_OS and not a.extra}
                           if HOST_OS == "Linux" else set())
            if other:
                lab = QLabel(f"No package for {where} in this release - only "
                             + ", ".join(f".{t}" if t in ("deb", "rpm") else t for t in other)
                             + " (listed below if you want one anyway).")
            else:
                lab = QLabel(f"No build for this computer ({where}) in this release.")
            lab.setObjectName("muted")
            pc.addWidget(lab, 1)
        else:
            state = asset_state(self.entry, rel, best, records, root, nightly)[0] if root else ""
            if state == "have":
                btn = small(flat(QPushButton("✓ Have the build for this PC")))
                btn.setEnabled(False)
            else:
                btn = small(face(QPushButton("Update for this PC" if state == "old" else "Get for this PC"), "a"))
                btn.clicked.connect(lambda: self.app.queue_files(self.entry, nightly, [best]))
            btn.setToolTip(f"Best match for this computer ({where}):\n{best.name}")
            lab = QLabel(f"{_esc(best.name)}  <span style='color:{C['muted']}'>({where})</span>")
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            pc.setSpacing(16)
            pc.addWidget(btn, 0, Qt.AlignVCenter)
            pc.addWidget(lab, 1)
        self.body_lay.addLayout(pc)
        self.body_lay.addSpacing(8)

        shown_oses = set(self.app.cfg["show_oses"])
        extras = self.app.cfg["show_extras"]
        order = {o: i for i, o in enumerate(T.ALL_OSES + ["Other"])}
        assets = [a for a in rel.assets
                  if (a.os in shown_oses or (a.os == "Other" and extras)) and (extras or not a.extra)]
        assets.sort(key=lambda a: (order.get(a.os, 99), bool(a.extra), a.name.lower()))
        if not assets:
            hidden = len(rel.assets)
            msg = "No files for the operating systems you show" if hidden else "This release has no files"
            if hidden:
                msg += f" ({hidden} hidden - change what's shown in Settings)."
            self.body_lay.addWidget(QLabel(msg))
            return
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)
        last_os = None
        for row, a in enumerate(assets):
            os_chip = chip(a.os, OS_COLORS.get(a.os, C["edge"]), C["on_yellow"] if a.os == "Linux" else "white")
            os_chip.setVisible(a.os != last_os)
            os_chip.setFixedWidth(78)
            os_chip.setAlignment(Qt.AlignCenter)
            last_os = a.os
            desc = a.name
            if a.extra:
                desc += f"   [{T.EXTRA_DIRS.get(a.extra, a.extra)}]"
            elif a.os == "Linux":
                desc += f"   [{T.linux_format(a.name)}]"
            name = QLabel(desc)
            name.setToolTip(f"{a.name}\n{a.url}")
            name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            name.setTextInteractionFlags(Qt.TextSelectableByMouse)
            size = QLabel(T.human(a.size) if a.size else "")
            size.setObjectName("muted")
            state, ver = asset_state(self.entry, rel, a, records, root, nightly) if root else ("", "")
            if state == "old" and a.name not in outdated:
                state = ""                    # only the file that replaces yours says "OLD"
            if state == "have":
                st = chip("✓ HAVE", C["green"])
            elif state == "old":
                st = chip(f"OLD {_short(ver, 12)}", C["red"])
                st.setToolTip(f"You have {ver}; this file is {rel.version}")
            else:
                st = QLabel("")
            if state == "have":
                btn = flat(QPushButton("Download"))
                btn.setEnabled(False)
                btn.setToolTip("Already downloaded and up to date")
            else:
                btn = face(QPushButton("Update" if state == "old" else "Download"), "a" if state == "old" else "y")
                btn.clicked.connect(lambda _=False, a=a: self.app.queue_files(self.entry, nightly, [a]))
            grid.addWidget(os_chip, row, 0)
            grid.addWidget(name, row, 1)
            grid.addWidget(size, row, 2, Qt.AlignRight)
            grid.addWidget(st, row, 3)
            grid.addWidget(btn, row, 4)
        self.body_lay.addLayout(grid)
        hidden = len(rel.assets) - len(assets)
        if hidden:
            note = QLabel(f"{hidden} more file(s) hidden by your Settings (OS filter / extra files).")
            note.setObjectName("muted")
            self.body_lay.addSpacing(4)
            self.body_lay.addWidget(note)


def _short(text, n):
    return text if len(text) <= n else text[: n - 1] + "…"


def _esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------
# Emulators / Launchers / Tools page
# --------------------------------------------------------------------------
class ListPage(QWidget):
    """The Emulators, Launchers or Tools tab: the toolbar (search, filters, Check for updates, Update all,
    Download all...) above a scrolling list of cards."""
    def __init__(self, app, kind, entries):
        super().__init__()
        self.app, self.kind = app, kind
        self.setObjectName("page")
        self.cards = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 6)

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name or system (e.g. SNES, PlayStation 2)..." if kind == "emulator"
                                       else "Search name or description...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        self.only_installed = QCheckBox("Installed")
        self.only_updates = QCheckBox("Updates")
        self.only_installed.setToolTip("Only show what you have downloaded")
        self.only_updates.setToolTip("Only show entries with a newer version than yours")
        self.only_installed.toggled.connect(self.apply_filter)
        self.only_updates.toggled.connect(self.apply_filter)
        self.only_favs = QCheckBox("★ Favourites")
        self.only_favs.setToolTip("Only show your favourites")
        self.show_hidden = QCheckBox("Show hidden")
        self.show_hidden.setToolTip("Also show the entries you've hidden")
        self.only_favs.toggled.connect(self.apply_filter)
        self.show_hidden.toggled.connect(self.apply_filter)
        check = face(QPushButton("Check for updates"), "x")
        check.setToolTip("Ask every source for its latest release")
        check.clicked.connect(self.check_all)
        upd = face(QPushButton("Update all"), "a")
        upd.setToolTip("Download newer versions of everything you have on this page")
        upd.clicked.connect(lambda: self.app.queue_update(self.entries()))
        bar.addWidget(self.search, 1)
        bar.addWidget(self.only_favs)
        bar.addWidget(self.only_installed)
        bar.addWidget(self.only_updates)
        bar.addWidget(self.show_hidden)
        bar.addWidget(check)
        bar.addWidget(upd)
        self.get_all = face(QPushButton("Download all"), "y")
        self.get_all.clicked.connect(lambda: self.app.download_all(
            [c.entry for c in self.cards.values() if not c.hidden]))
        bar.addWidget(self.get_all)
        self.update_collection()
        add = face(QPushButton("+ Custom"), "b")
        add.setToolTip(f"Add your own {T.CUSTOM_WHAT[kind]} from a GitHub repository or a download link")
        add.clicked.connect(lambda: self.app.add_custom(kind))
        bar.addWidget(add)
        verify = face(QPushButton("Verify files"), "y")
        verify.setToolTip(f"Check every downloaded and archived {T.CUSTOM_WHAT[kind]} file on this tab "
                          "against its recorded checksum")
        verify.clicked.connect(lambda: self.app.verify(kind))
        bar.addWidget(verify)
        lay.addLayout(bar)
        self.count_lab = QLabel()
        self.count_lab.setObjectName("muted")
        lay.addWidget(self.count_lab)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("listInner")
        self.list_lay = QVBoxLayout(inner)
        self.list_lay.setContentsMargins(0, 4, 6, 4)
        self.list_lay.setSpacing(8)
        self.list_lay.addStretch()
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)
        self.scroll = scroll
        for e in entries:
            self.add_entry(e)

    def entries(self):
        return [c.entry for c in self.cards.values()]

    def update_collection(self):
        """Label / explain the Download all button for the Collection setting."""
        mode = self.app.cfg.get("collection", "normal")
        _, label, help_text = COLLECTIONS.get(mode, COLLECTIONS["normal"])
        self.get_all.setText(label)
        self.get_all.setToolTip(help_text + "\nOnly the operating systems ticked in Settings; hidden entries "
                                "are skipped. Asks first (Settings > Downloads > Collection).")

    def add_entry(self, entry):
        card = Card(self.app, entry)
        self.cards[entry.id] = card
        self.list_lay.insertWidget(self.list_lay.count() - 1, card)
        data = self.app.worker.icon(entry)
        if data:
            card.set_icon(data)
        card.refresh()
        self.resort()

    def resort(self):
        """Favourites first, then by name (custom emulators after the built-in ones)."""
        cards = sorted(self.cards.values(), key=lambda c: (not c.favorite, bool(c.entry.cfg.get("custom")),
                                                             c.entry.name.lower()))
        for i, c in enumerate(cards):
            self.list_lay.removeWidget(c)
            self.list_lay.insertWidget(i, c)
        self.apply_filter()

    def remove_entry(self, eid):
        card = self.cards.pop(eid, None)
        if card:
            card.setParent(None)
            card.deleteLater()
        self.apply_filter()

    def check_all(self):
        for c in self.cards.values():
            for ch in c.channels:
                self.app.worker.fetch(c.entry, ch)
        self.app.statusBar().showMessage(f"Checking {len(self.cards)} source(s)...", 5000)

    def refresh_all(self):
        for c in self.cards.values():
            c.refresh()
        self.apply_filter()

    def apply_filter(self):
        """Show only the cards that match the search words and the ticked filters, and update the
        "Showing X of Y" line."""
        words = self.search.text().lower().split()
        shown = 0
        for c in self.cards.values():
            ok = all(w in c.entry.search_text() for w in words)
            ok &= not c.hidden or self.show_hidden.isChecked()
            ok &= not self.only_favs.isChecked() or c.favorite
            ok &= not self.only_installed.isChecked() or c.installed
            ok &= not self.only_updates.isChecked() or bool(c.outdated)
            c.setVisible(ok)
            shown += ok
        n_upd = sum(bool(c.outdated) for c in self.cards.values())
        n_have = sum(c.installed for c in self.cards.values())
        n_hidden = sum(c.hidden for c in self.cards.values())
        self.count_lab.setText(f"Showing {shown} of {len(self.cards)}   ·   {n_have} installed"
                               f"   ·   {n_upd} with updates"
                               + (f"   ·   {n_hidden} hidden" if n_hidden else ""))


# --------------------------------------------------------------------------
# Settings page
# --------------------------------------------------------------------------
class SettingsPage(QWidget):
    """The Settings tab: download location, GitHub token, old versions, what's shown,
    downloads, appearance, backup and about. Most choices are saved as soon as they change
    (through MainWindow.set_option)."""
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        cfg = app.cfg
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("listInner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        def section(title, help_text=""):
            """A titled box on the Settings page (with optional help text); returns its layout."""
            box = QFrame()
            box.setObjectName("section")
            v = QVBoxLayout(box)
            v.setContentsMargins(16, 12, 16, 14)
            h = QLabel(title)
            h.setObjectName("h2")
            v.addWidget(h)
            if help_text:
                t = QLabel(help_text)
                t.setObjectName("muted")
                t.setWordWrap(True)
                t.setOpenExternalLinks(True)
                v.addWidget(t)
            lay.addWidget(box)
            return v

        # download location
        v = section("DOWNLOAD LOCATION",
                    f"The main folder. Everything is saved in it, in three folders: {T.EMULATORS_DIR}, "
                    f"{T.LAUNCHERS_DIR} and {T.TOOLS_DIR}, with one folder inside for each program. "
                    "The layout is the same as emutracker.py uses, so the command-line script can share "
                    "it. The emulators, launchers and tools can each have a folder of their own "
                    "instead, e.g. on another drive; leave a row empty to use the main folder.")
        row = QHBoxLayout()
        self.root_edit = QLineEdit(cfg["root"])
        self.root_edit.setPlaceholderText("Not set - you'll be asked on your first download")
        self.root_edit.editingFinished.connect(lambda: self.app.set_root(self.root_edit.text().strip()))
        browse = face(QPushButton("Browse..."), "x")
        browse.clicked.connect(self.browse)
        row.addWidget(self.root_edit, 1)
        row.addWidget(browse)
        v.addLayout(row)
        # a folder of their own for the emulators, launchers and tools (empty = the default,
        # a folder of their own inside the main folder above)
        self.own_edits = {}
        for kind, key in T.FOLDER_SETTINGS.items():
            row = QHBoxLayout()
            lab = QLabel(f"{FOLDER_TITLES[kind]}:")
            lab.setMinimumWidth(130)
            edit = QLineEdit(cfg.get(key, ""))
            edit.editingFinished.connect(lambda k=kind, e=edit: self.app.set_own_folder(k, e.text().strip()))
            pick = face(QPushButton("Browse..."), "x")
            pick.clicked.connect(lambda _=False, k=kind: self.browse_own(k))
            reset = QPushButton("Default")
            reset.setToolTip(f"Use the {FOLDER_DIRS[kind]} folder inside the main download folder again")
            reset.clicked.connect(lambda _=False, k=kind: self.app.set_own_folder(k, ""))
            row.addWidget(lab)
            row.addWidget(edit, 1)
            row.addWidget(pick)
            row.addWidget(reset)
            v.addLayout(row)
            self.own_edits[kind] = edit
        self.update_folder_hints()

        # token
        v = section("GITHUB API TOKEN",
                    "Optional, but recommended: without one GitHub allows 60 checks an hour, with "
                    "one 5,000. Create token opens GitHub's page for a new token, already filled in "
                    "(public repositories, read-only, no permissions): sign in, press Generate token "
                    "and paste it here.")
        row = QHBoxLayout()
        self.token_edit = QLineEdit(cfg["token"])
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("github_pat_...")
        self.token_edit.editingFinished.connect(self.save_token)
        show = QCheckBox("Show")
        show.toggled.connect(lambda on: self.token_edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        test = face(QPushButton("Test"), "y")
        test.clicked.connect(self.test_token)
        create = face(QPushButton("Create token"), "x")
        create.setToolTip("Opens github.com in your web browser")
        create.clicked.connect(lambda: open_url(QUrl(T.token_create_url())))
        row.addWidget(self.token_edit, 1)
        row.addWidget(show)
        row.addWidget(test)
        row.addWidget(create)
        v.addLayout(row)
        self.token_msg = QLabel("")
        self.token_msg.setWordWrap(True)
        v.addWidget(self.token_msg)

        # archive
        v = section("OLD VERSIONS",
                    "When a newer version is downloaded, the one it replaces is moved to an "
                    "_archive folder next to it (or deleted).")
        form = QFormLayout()
        self.keep = QSpinBox()
        self.keep.setRange(0, 999)
        self.keep.setSpecialValueText("All")
        self.keep.setValue(int(cfg["keep_archived"]))
        self.keep.setFixedWidth(110)
        self.keep.setToolTip("How many old versions to keep in each _archive folder (All = never remove)")
        self.keep.valueChanged.connect(lambda n: self.app.set_option("keep_archived", n))
        self.policy = QComboBox()
        self.policy.addItems(["Archive them", "Delete them"])
        self.policy.setFixedWidth(200)
        self.policy.setCurrentIndex(1 if cfg["old_versions"] == "delete" else 0)
        self.policy.currentIndexChanged.connect(
            lambda i: self.app.set_option("old_versions", "delete" if i else "archive"))
        keep_row = QHBoxLayout()
        keep_row.addWidget(self.keep)
        self.trim_btn = small(flat(QPushButton("Trim now")))
        self.trim_btn.setToolTip("The limit normally applies when another old version is archived.\n"
                                 "This applies it to every emulator now (it says how much it frees first).")
        self.trim_btn.clicked.connect(lambda: self.app.trim_archives())
        keep_row.addWidget(self.trim_btn)
        keep_row.addStretch()
        form.addRow("Versions to keep in the archive:", keep_row)
        form.addRow("Replaced versions:", self.policy)
        v.addLayout(form)

        # what's shown
        v = section("SHOW DOWNLOADS FOR", "Which operating systems' files are listed when you expand an emulator.")
        row = QHBoxLayout()
        self.os_boxes = {}
        for o in T.ALL_OSES:
            cb = QCheckBox(o)
            cb.setChecked(o in cfg["show_oses"])
            cb.toggled.connect(self.save_oses)
            self.os_boxes[o] = cb
            row.addWidget(cb)
        row.addStretch()
        v.addLayout(row)
        self.extras = QCheckBox("Also list extra files (source code, debug symbols, checksums, servers...)")
        self.extras.setChecked(bool(cfg["show_extras"]))
        self.extras.toggled.connect(lambda on: self.app.set_option("show_extras", on))
        v.addWidget(self.extras)

        # performance
        v = section("DOWNLOADS")
        form = QFormLayout()
        self.jobs = QSpinBox()
        self.jobs.setRange(1, 8)
        self.jobs.setFixedWidth(110)
        self.jobs.setValue(int(cfg["jobs"]))
        self.jobs.valueChanged.connect(lambda n: self.app.set_option("jobs", n))
        form.addRow("Files downloaded at the same time (per emulator):", self.jobs)
        v.addLayout(form)
        self.unpack = QCheckBox("Unpack downloads (.zip, .7z, .tar) into a ready-to-run folder next to each file")
        self.unpack.setToolTip("The downloaded archive is kept. When a new version arrives, the old\n"
                               "unpacked folder is archived (or deleted) along with the old file.")
        self.unpack.setChecked(bool(T.SETTINGS["unpack"]))
        self.unpack.toggled.connect(self.app.set_unpack)
        v.addWidget(self.unpack)
        row = QHBoxLayout()
        row.addWidget(QLabel("Collection:"))
        self.collection = QComboBox()
        for key, (name, _, _) in COLLECTIONS.items():
            self.collection.addItem(name, key)
        self.collection.setCurrentIndex(max(0, self.collection.findData(cfg.get("collection", "normal"))))
        self.collection.setFixedWidth(220)
        row.addWidget(self.collection)
        row.addStretch()
        v.addLayout(row)
        self.collection_help = QLabel()
        self.collection_help.setObjectName("muted")
        self.collection_help.setWordWrap(True)
        v.addWidget(self.collection_help)

        def collection_changed(i):
            key = self.collection.itemData(i)
            hoard = key != "normal"
            self.collection_help.setText(
                COLLECTIONS[key][2]
                + (" Only the operating systems ticked above are included. This can mean hundreds of "
                   "gigabytes, and nightly builds change often - set 'Versions to keep in the archive' "
                   "so old ones don't pile up." if hoard else ""))
            if key != cfg.get("collection", "normal"):
                self.app.set_option("collection", key)
        self.collection.currentIndexChanged.connect(collection_changed)
        collection_changed(self.collection.currentIndex())
        sel_note = QLabel("")
        sel_note.setObjectName("muted")
        sel_note.setWordWrap(True)
        self.sel_note = sel_note
        v.addWidget(sel_note)

        # appearance
        v = section("APPEARANCE", "Colours inspired by classic consoles.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme:"))
        self.theme = QComboBox()
        for key, (name, _) in THEMES.items():
            self.theme.addItem(name + (" (default)" if key == DEFAULT_THEME else ""), key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(CURRENT_THEME)))
        self.theme.setFixedWidth(260)
        row.addWidget(self.theme)
        row.addStretch()
        v.addLayout(row)
        self.theme.currentIndexChanged.connect(lambda i: self.app.switch_theme(self.theme.itemData(i)))

        # backup
        v = section("BACKUP", "Save your settings, favourites, hidden entries and custom entries to a "
                              "file, e.g. to set up another computer the same way.")
        row = QHBoxLayout()
        exp = face(QPushButton("Export..."), "x")
        exp.clicked.connect(self.app.export_settings)
        imp = face(QPushButton("Import..."), "y")
        imp.clicked.connect(self.app.import_settings)
        self.export_token = QCheckBox("Include the GitHub token (keep that file private)")
        row.addWidget(exp)
        row.addWidget(imp)
        row.addWidget(self.export_token)
        row.addStretch()
        v.addLayout(row)

        # app data
        v = section("APP DATA",
                    "Where Emu Tracker keeps its settings, favourites, hidden entries and your own icons. "
                    "Keep them with your collection, e.g. on an external drive or NAS, and another "
                    "computer can use the same setup: choose the same folder here on that computer. "
                    "(Your downloads go where Download location says.)")
        loc = T.data_location()
        row = QHBoxLayout()
        self.data_edit = QLineEdit(loc["folder"])
        self.data_edit.setReadOnly(True)
        self.data_edit.setPlaceholderText(f"This computer: {T.default_app_dirs()[0]}")
        data_browse = face(QPushButton("Browse..."), "x")
        data_browse.clicked.connect(self.browse_data)
        with_coll = QPushButton("With my collection")
        with_coll.setToolTip(f"The {T.DATA_IN_COLLECTION} folder inside your main download folder")
        with_coll.clicked.connect(self.data_with_collection)
        here = QPushButton("This computer")
        here.setToolTip("The usual place on this computer (the default)")
        here.clicked.connect(lambda: self.set_data_choice(""))
        row.addWidget(self.data_edit, 1)
        row.addWidget(data_browse)
        row.addWidget(with_coll)
        row.addWidget(here)
        v.addLayout(row)
        form = QFormLayout()
        self.data_token = QComboBox()
        self.data_token.addItem("On this computer (recommended)", "computer")
        self.data_token.addItem("With the app data", "data")
        self.data_token.setCurrentIndex(max(0, self.data_token.findData(loc["token"])))
        self.data_token.setFixedWidth(300)
        self.data_cache = QComboBox()
        self.data_cache.addItem("On this computer", "computer")
        self.data_cache.addItem("With the app data", "data")
        self.data_cache.setCurrentIndex(max(0, self.data_cache.findData(loc["cache"])))
        self.data_cache.setFixedWidth(300)
        self.data_cache.setToolTip("Release information and icons. They can always be downloaded again;\n"
                                   "on this computer they load faster than from a network share.")
        form.addRow("GitHub token:", self.data_token)
        form.addRow("Cache (release info, icons):", self.data_cache)
        v.addLayout(form)
        row = QHBoxLayout()
        apply_data = face(QPushButton("Apply and restart"), "y")
        apply_data.clicked.connect(lambda: self.app.change_data_location(
            self.data_edit.text().strip(), self.data_token.currentData(), self.data_cache.currentData()))
        row.addWidget(apply_data)
        self.data_msg = QLabel("")
        self.data_msg.setWordWrap(True)
        row.addWidget(self.data_msg, 1)
        v.addLayout(row)
        self.set_data_choice(loc["folder"])
        if T.DATA_FALLBACK:
            self.data_msg.setText(f"{loc['folder']} isn't there, so this computer's settings are used this "
                                  f"time. Connect the drive and restart, or choose This computer to stop using it.")
            self.data_msg.setStyleSheet(f"color:{C['red']}; font-weight:bold;")

        # about
        v = section("ABOUT")
        about = QLabel(
            f"<b>{APP_NAME} {__version__}</b> - downloads emulators, launchers and tools from their "
            f"official release pages and keeps them up to date.<br>"
            f"Emulators, launchers and tools are third-party software under their own licences; this "
            f"tool is not affiliated with any of them.<br>"
            f"Free software under the GNU General Public License, version 3 or later - "
            f"it comes with no warranty.<br>"
            f"Built with Qt / PySide6 (LGPL-3.0). Title font: Russo One (SIL Open Font License).<br><br>"
            f"Settings: {_esc(str(CONFIG_DIR))}<br>Cache: {_esc(str(CACHE_DIR))}")
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(about)
        trivia = QCheckBox("Show retro gaming trivia in the title bar (changes every 10 seconds; click it for the next one)")
        trivia.setChecked(bool(cfg.get("show_trivia", True)))
        trivia.toggled.connect(lambda on: self.app.set_option("show_trivia", on))
        v.addWidget(trivia)
        row = QHBoxLayout()
        self.update_check = flat(QPushButton("Check for app updates"))
        self.update_check.clicked.connect(lambda: self.app.check_remote(manual=True))
        self.update_msg = QLabel("")
        self.update_msg.setWordWrap(True)
        self.update_msg.setOpenExternalLinks(True)
        if not app_repo():
            self.update_check.setEnabled(False)
            self.update_msg.setText("Update checks and emulator-list updates start once the project is "
                                    "published on GitHub (APP_REPO in src/emutracker/tracker.py).")
            self.update_msg.setObjectName("muted")
        row.addWidget(self.update_check)
        row.addWidget(self.update_msg, 1)
        v.addLayout(row)
        lay.addStretch()
        self.update_sel_note()

    def update_sel_note(self):
        root = self.app.cfg.root
        if root and (root / T.SELECTION_FILE).exists():
            self.sel_note.setText(f"Folder layout, unpacking and extra-file choices come from "
                                  f"{root / T.SELECTION_FILE} (change them with emutracker.py --select).")
        else:
            self.sel_note.setText("Files are saved in OS folders, e.g. Dolphin/Windows/...")

    def browse(self):
        d = pick_directory(self, "Choose the download folder", self.root_edit.text() or str(Path.home()))
        if d:
            self.root_edit.setText(d)
            self.app.set_root(d)

    def browse_own(self, kind):
        """Browse... next to the emulators / launchers / tools folder."""
        start = self.own_edits[kind].text() or self.root_edit.text() or str(Path.home())
        d = pick_directory(self, f"Choose the folder for the {FOLDER_WHAT[kind]}", start)
        if d:
            self.app.set_own_folder(kind, d)

    def update_folder_hints(self):
        """Show in each empty folder row where its default is, under the main folder."""
        master = T.FOLDERS.get("master") or self.app.cfg.chosen
        for kind, edit in self.own_edits.items():
            edit.setPlaceholderText(f"Default: {Path(master) / FOLDER_DIRS[kind]}" if master else
                                    f"Default: <main folder>/{FOLDER_DIRS[kind]}")

    def save_token(self):
        self.app.set_token(self.token_edit.text().strip())

    def set_data_choice(self, folder):
        """Show a data folder choice ("" = this computer); nothing moves until Apply and restart."""
        self.data_edit.setText(folder)
        for combo in (self.data_token, self.data_cache):
            combo.setEnabled(bool(folder))       # with the data on this computer, so are they
            if not folder:
                combo.setCurrentIndex(0)

    def browse_data(self):
        d = pick_directory(self, "Choose a folder for Emu Tracker's data",
                           self.data_edit.text() or str(self.app.cfg.chosen or Path.home()))
        if d:
            self.set_data_choice(d)

    def data_with_collection(self):
        chosen = self.app.cfg.chosen
        if not chosen:
            QMessageBox.information(self, APP_NAME, "Choose a download location first (Download location above).")
            return
        self.set_data_choice(str(chosen / T.DATA_IN_COLLECTION))

    def test_token(self):
        self.save_token()
        if not self.app.cfg["token"]:
            self.token_msg.setText("No token entered.")
            return
        self.token_msg.setText("Asking GitHub...")
        self.app.worker.check_token()

    def token_result(self, ok, msg):
        self._token_ok = ok
        color = C["green"] if ok else (C["red"] if ok is False else C["edge"])
        self.token_msg.setText(msg)
        self.token_msg.setStyleSheet(f"color:{color}; font-weight:bold;")

    def recolor(self):
        if hasattr(self, "_token_ok"):
            self.token_result(self._token_ok, self.token_msg.text())

    def save_oses(self):
        self.app.set_option("show_oses", [o for o, cb in self.os_boxes.items() if cb.isChecked()])


# --------------------------------------------------------------------------
# Download queue + activity log (bottom panel)
# --------------------------------------------------------------------------
class JobRow(QFrame):
    """One download job in the Downloads panel: its title, state badge (QUEUED / DOWNLOADING /
    DONE...), Pause / Resume / Cancel buttons and a progress bar per file."""
    STATES = {"queued": ("QUEUED", "edge"), "running": ("DOWNLOADING", "blue"),     # label, colour name
              "updated": ("DONE", "green"), "up to date": ("UP TO DATE", "green"), "unpacked": ("UNPACKED", "green"),
              "skipped": ("NOTHING TO DO", "edge"), "failed": ("FAILED", "red"),
              "no disk space": ("NO DISK SPACE", "red"),
              "paused": ("PAUSED", "yellow"), "cancelled": ("CANCELLED", "edge")}

    def __init__(self, title, detail, on_action=None):
        super().__init__()
        self.setObjectName("jobRow")
        self.done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(3)
        top = QHBoxLayout()
        self.title, self.detail = title, detail
        self.finished = {}                      # file key -> ok
        t = QLabel(f"<b>{_esc(title)}</b>  <span style='color:{C['muted']}'>{_esc(detail)}</span>")
        self.title_label = t
        t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(t, 1)
        self.state = QLabel()
        self.buttons = {}
        for name, tip in (("pause", "Pause - the partial download is kept and Resume carries on"),
                          ("resume", "Carry on downloading from where it stopped"),
                          ("cancel", "Cancel - the partial download is deleted")):
            b = flat(QPushButton(name.capitalize()))
            b.setToolTip(tip)
            b.setFixedHeight(26)
            b.setStyleSheet("padding: 1px 10px; border-radius: 8px; font-size: 8pt;")
            b.clicked.connect(lambda _=False, n=name: on_action and on_action(n))
            self.buttons[name] = b
            top.addWidget(b)
        top.addWidget(self.state)
        lay.addLayout(top)
        self.err = QLabel()
        self.err.setWordWrap(True)
        self.err.setStyleSheet(f"color:{C['red']};")
        self.err.hide()
        lay.addWidget(self.err)
        self.files_lay = QVBoxLayout()
        self.files_lay.setSpacing(2)
        lay.addLayout(self.files_lay)
        self.files = {}
        self.set_state("queued", "")

    def set_state(self, state, detail):
        """Show the job's new state and the buttons that make sense for it."""
        label, color = self.STATES.get(state, (state.upper(), "edge"))
        color = C[color]
        self.state.setText(label)
        self.state.setStyleSheet(f"background:{color}; color:white; border-radius:7px; padding:1px 8px;"
                                 f" font-weight:bold; font-size:8pt;")
        self.status = state
        self.done = state not in ("queued", "running", "paused")
        self.buttons["pause"].setVisible(state in ("queued", "running"))
        self.buttons["resume"].setVisible(state == "paused")
        self.buttons["cancel"].setVisible(state in ("queued", "running", "paused"))
        if detail and state == "failed":
            self.err.setText(detail)
            self.err.show()

    def file_start(self, key, name, total, already):
        """Add (or reuse) a file's row: its name, a progress bar and a size / speed line."""
        if key not in self.files:
            row = QHBoxLayout()
            lab = QLabel(name)
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            bar = QProgressBar()
            bar.setFixedWidth(260)
            bar.setTextVisible(False)          # text is unreadable over the green blocks
            info = QLabel()
            info.setObjectName("muted")
            info.setFixedWidth(170)
            info.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(lab, 1)
            row.addWidget(info)
            row.addWidget(bar)
            self.files_lay.addLayout(row)
            self.files[key] = [info, bar, total]
        self.files[key][2] = total
        self.files[key][1].setRange(0, 1000 if total else 0)     # 0..0 = busy, size unknown
        self.file_update(key, already)

    def file_update(self, key, done):
        info, bar, total = self.files[key]
        if total:
            bar.setValue(int(done * 1000 / total))
            info.setText(f"{T.human(done)} / {T.human(total)}")
        else:
            info.setText(T.human(done))

    def file_status(self, key, text):
        if key in self.files:
            self.files[key][0].setText(text)

    def file_finish(self, key, ok):
        if key in self.files:
            info, bar, _total = self.files[key]
            bar.setRange(0, 1000)
            bar.setValue(1000 if ok else bar.value())
            info.setText("✓ done" if ok else "✗ failed")
            self.finished[key] = ok
            self._color_file(key)

    def _color_file(self, key):
        info, bar, _ = self.files[key]
        ok = self.finished[key]
        info.setStyleSheet(f"color:{C['green'] if ok else C['red']}; font-weight:bold;")
        if not ok:
            bar.setStyleSheet(f"QProgressBar::chunk {{ background: {C['red']}; }}")

    def recolor(self):
        """After a theme change."""
        self.title_label.setText(f"<b>{_esc(self.title)}</b>  "
                                 f"<span style='color:{C['muted']}'>{_esc(self.detail)}</span>")
        self.err.setStyleSheet(f"color:{C['red']};")
        self.set_state(self.status, "")
        for key in self.finished:
            self._color_file(key)


class BottomPanel(QTabWidget):
    """The panel at the bottom of the window: the Downloads tab (one JobRow per job) and the
    Activity log tab (everything the background work prints)."""
    def __init__(self, on_action=None):
        super().__init__()
        self.setObjectName("bottom")          # its tabs can have their own colour (bottom_accent)
        self.jobs = {}
        self.on_action = on_action            # (job id, "pause" / "resume" / "cancel")
        dl = QWidget()
        dl.setObjectName("page")
        v = QVBoxLayout(dl)
        v.setContentsMargins(8, 8, 8, 8)
        top = QHBoxLayout()
        self.summary = QLabel("No downloads yet. Expand an emulator and press Download.")
        self.summary.setObjectName("muted")
        clear = flat(QPushButton("Clear finished"))
        clear.clicked.connect(self.clear_finished)
        top.addWidget(self.summary, 1)
        top.addWidget(clear)
        v.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("listInner")
        self.jobs_lay = QVBoxLayout(inner)
        self.jobs_lay.setContentsMargins(0, 0, 4, 0)
        self.jobs_lay.setSpacing(5)
        self.jobs_lay.addStretch()
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)
        self.addTab(dl, "Downloads")

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.addTab(self.log, "Activity log")

    def job_state(self, job_id, state, detail):
        if state == "queued":
            title, _, label = detail.partition("|")
            row = JobRow(title, label, lambda action, j=job_id: self.on_action and self.on_action(j, action))
            self.jobs[job_id] = row
            self.jobs_lay.insertWidget(0, row)
            self.setCurrentIndex(0)
        elif job_id in self.jobs:
            self.jobs[job_id].set_state(state, detail)
        self.update_summary()

    def update_summary(self):
        active = sum(r.status in ("queued", "running") for r in self.jobs.values())
        failed = sum(r.done and r.state.text() in ("FAILED", "NO DISK SPACE") for r in self.jobs.values())
        self.setTabText(0, f"Downloads ({active})" if active else "Downloads")
        if self.jobs:
            paused = sum(r.status == "paused" for r in self.jobs.values())
            self.summary.setText(f"{active} active   ·   {sum(r.done for r in self.jobs.values())} finished"
                                 + (f"   ·   {paused} paused" if paused else "")
                                 + (f"   ·   {failed} failed - see the Activity log" if failed else ""))

    def remove_row(self, job_id):
        row = self.jobs.pop(job_id, None)
        if row is not None:
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self.update_summary()

    def clear_finished(self):
        for jid in [j for j, r in self.jobs.items() if r.done]:
            self.remove_row(jid)


# --------------------------------------------------------------------------
# Release notes window (the card's Notes button)
# --------------------------------------------------------------------------
def _html_to_markdown(line):
    """HTML inside Markdown notes (badges, <a>, <br>...) as plain Markdown: Qt's Markdown reader
    drops most of a document that contains raw HTML (gopher64's notes start with an itch.io
    badge). Links stay links, images go, other tags are removed."""
    line = re.sub(r"<img\b[^>]*>", "", line, flags=re.I)
    line = re.sub(r"<br\s*/?>", "  \n", line, flags=re.I)

    def link(m):
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        return f"[{text}]({m.group(1)})" if text else ""
    line = re.sub(r"""<a\b[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>""", link, line, flags=re.I | re.S)
    return re.sub(r"</?[a-zA-Z][^>]*>", "", line)


def notes_markdown(text):
    """Release notes ready for Qt's Markdown view. GitHub-style: a single line break is shown
    as one (standard Markdown would join the lines into a paragraph), and HTML is turned into
    Markdown. Code blocks are left alone."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            out.append(line)
            continue
        if not fenced:
            line = _html_to_markdown(line)
        out.append(line if fenced or not line.strip() else line.rstrip() + "  ")
    return "\n".join(out)


CHANGELOG_HEADING = re.compile(r"what'?s\s+(changed|new)|change\s*log|^changes$|release\s+notes", re.I)


def scroll_to_changelog(view):
    """Open release notes at their changelog when it comes after other text (some projects
    put download instructions first): the first heading like "What's Changed" / "Changelog"."""
    block = view.document().firstBlock()
    while block.isValid():
        if block.blockFormat().headingLevel() and CHANGELOG_HEADING.search(block.text().strip()):
            if block != view.document().firstBlock():
                top = view.document().documentLayout().blockBoundingRect(block).top()
                view.verticalScrollBar().setValue(int(top))
            return
        block = block.next()


class NotesDialog(QDialog):
    """Release notes for one emulator: a tab per channel (stable / nightly) when it follows both."""

    def __init__(self, parent, entry, tabs):
        super().__init__(parent)
        self.setWindowTitle(f"{entry.name} - release notes")
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        views = QTabWidget() if len(tabs) > 1 else None
        for label, rel in tabs:
            page = QWidget()
            pl = QVBoxLayout(page)
            pl.setContentsMargins(0, 6, 0, 0) if views else pl.setContentsMargins(0, 0, 0, 0)
            head = QLabel(f"{entry.name} {rel.version}" + (f"  ·  released {rel.date}" if rel.date else ""))
            head.setObjectName("h2")
            pl.addWidget(head)
            links = self.links(entry, rel)
            if links:
                pl.addWidget(links)
            view = QTextBrowser()
            view.setOpenLinks(False)            # links open in the browser, not in this box
            view.anchorClicked.connect(open_url)
            view.setMarkdown(notes_markdown(rel.notes))
            QTimer.singleShot(0, lambda v=view: scroll_to_changelog(v))      # once it's laid out
            pl.addWidget(view, 1)
            if views:
                views.addTab(page, label)
            else:
                lay.addWidget(page, 1)
        if views:
            lay.addWidget(views, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def links(entry, rel):
        """Clickable links under the title: the project (repository / website) and this release."""
        def link(url, text=None):
            short = text or re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
            return f"<a href='{_esc(url)}' style='color: {C['purple']};'>{_esc(short)}</a>"
        parts = []
        project = T.project_page(entry.cfg)
        if project:
            parts.append("Project: " + link(project))
        release = rel.url or T.release_page(entry.cfg)
        if release and release != project:
            parts.append("This release: " + link(release, rel.version if rel.url else None))
        if not parts:
            return None
        lab = QLabel("&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts))
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(False)       # opened with open_url (clean environment in bundles)
        lab.linkActivated.connect(lambda url: open_url(QUrl(url)))
        lab.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lab.setToolTip("Opens in your web browser")
        return lab


# --------------------------------------------------------------------------
# Add a custom emulator, launcher or tool
# --------------------------------------------------------------------------
class CustomDialog(QDialog):
    """"+ Custom": add your own emulator, launcher or tool (kind "emulator" / "launcher" /
    "tool"), either from a GitHub repository or from direct download links (each with its
    operating system). The result is in result_cfg."""
    def __init__(self, parent, kind="emulator"):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(f"Add a custom {T.CUSTOM_WHAT[kind]}")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText({"emulator": "e.g. Lime3DS", "launcher": "e.g. Pegasus",
                                      "tool": "e.g. RomM"}[kind])
        # emulators list the systems they play; launchers and tools say what they do
        self.systems = QLineEdit()
        if kind == "emulator":
            self.systems.setPlaceholderText("optional, comma separated: Nintendo 3DS, ...")
        else:
            self.systems.setPlaceholderText("optional, one line: what it does")
        form.addRow("Name:", self.name)
        form.addRow("Systems:" if kind == "emulator" else "About:", self.systems)
        lay.addLayout(form)

        kind = QHBoxLayout()
        self.gh = QRadioButton("GitHub repository")
        self.links = QRadioButton("Direct download link(s)")
        self.gh.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.gh)
        grp.addButton(self.links)
        kind.addWidget(self.gh)
        kind.addWidget(self.links)
        kind.addStretch()
        lay.addLayout(kind)

        self.stack = QStackedWidget()
        gh_page = QWidget()
        g = QFormLayout(gh_page)
        g.setContentsMargins(0, 6, 0, 0)
        self.repo = QLineEdit()
        self.repo.setPlaceholderText("owner/repo  or  https://github.com/owner/repo")
        g.addRow("Repository:", self.repo)
        hint = QLabel("The latest release's files are listed by OS, like the built-in ones.")
        hint.setObjectName("muted")
        g.addRow("", hint)
        self.stack.addWidget(gh_page)

        link_page = QWidget()
        lv = QVBoxLayout(link_page)
        lv.setContentsMargins(0, 6, 0, 0)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Download URL", "OS"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(150)
        lv.addWidget(self.table)
        btns = QHBoxLayout()
        add = flat(QPushButton("+ Add link"))
        add.clicked.connect(self.add_row)
        rm = flat(QPushButton("− Remove selected"))
        rm.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        self.version = QLineEdit()
        self.version.setPlaceholderText("version label (optional)")
        btns.addWidget(add)
        btns.addWidget(rm)
        btns.addStretch()
        btns.addWidget(self.version)
        lv.addLayout(btns)
        self.add_row()
        self.stack.addWidget(link_page)
        lay.addWidget(self.stack)
        self.gh.toggled.connect(lambda on: self.stack.setCurrentIndex(0 if on else 1))

        self.error = QLabel("")
        self.error.setStyleSheet(f"color:{C['red']}; font-weight:bold;")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        face(bb.button(QDialogButtonBox.Ok), "a").setText("Add")
        bb.accepted.connect(self.validate)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_cfg = None

    def add_row(self):
        r = self.table.rowCount()
        self.table.insertRow(r)
        combo = QComboBox()
        combo.addItems(["Auto-detect"] + T.ALL_OSES)
        self.table.setCellWidget(r, 1, combo)

    def validate(self):
        """Check what was entered; show what's wrong, or build result_cfg and close the dialog."""
        name = self.name.text().strip()
        if not name:
            self.error.setText("Give it a name.")
            return
        # emulators: "systems" (a list); launchers / tools: "about" (one line)
        if self.kind == "emulator":
            described = {"systems": [s.strip() for s in self.systems.text().split(",") if s.strip()]}
        else:
            described = {"about": self.systems.text().strip()}
        if self.gh.isChecked():
            repo = T.github_repo(self.repo.text())
            if not repo:
                self.error.setText("Enter the repository as owner/repo or its GitHub link.")
                return
            self.result_cfg = {"name": name, "source": "github", "repo": repo, **described}
        else:
            urls = []
            for r in range(self.table.rowCount()):
                item = self.table.item(r, 0)
                url = item.text().strip() if item else ""
                if not url:
                    continue
                if not re.match(r"https?://", url):
                    self.error.setText(f"Not a web link: {url}")
                    return
                os_name = self.table.cellWidget(r, 1).currentText()
                if os_name == "Auto-detect":
                    os_name = T.detect_os(urllib.parse.unquote(url.split("?")[0].rsplit("/", 1)[-1]))
                    if not os_name:
                        self.error.setText(f"Can't tell which OS this is for - pick one: {url}")
                        return
                urls.append({"url": url, "os": os_name})
            if not urls:
                self.error.setText("Add at least one download link.")
                return
            self.result_cfg = {"name": name, "source": "static", "urls": urls, **described}
            if self.version.text().strip():
                self.result_cfg["version"] = self.version.text().strip()
        self.accept()


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------
class MainWindow(QMainWindow):
    """The app's window: banner, the Emulators / Launchers / Tools / Settings tabs and
    the bottom panel.
    It owns the settings (cfg), the release cache (store) and the background Worker, and holds
    the actions the pages call: downloads, updates, settings changes, import / export..."""
    def __init__(self, head_font):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 860)
        self.cfg = Config()
        self.store = ReleaseStore()
        self.bridge = Bridge()
        self.worker = Worker(self.cfg, self.store, self.bridge)
        self.custom = {}
        self._log_root = None
        self._health = {}

        sys.stdout = GuiStream(self.bridge, sys.__stdout__)
        # connected before the lists are built: icon downloads they start can finish before
        # this constructor does (the signal is queued and handled once the window runs)
        self.bridge.icon_ready.connect(self.on_icon)
        self.load_cached_definitions()
        self.sync_token_file()
        self.apply_backend()

        central = QWidget()
        central.setObjectName("page")
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.banner = Banner(head_font, self.cfg.get("show_trivia", True))
        v.addWidget(self.banner)
        split = QSplitter(Qt.Vertical)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        emus = [Entry("emulator", k, c) for k, c in T.EMULATORS.items()]
        emus.sort(key=lambda e: (bool(e.cfg.get("custom")), e.name.lower()))
        self.emu_page = ListPage(self, "emulator", emus)
        self.tabs.addTab(self.emu_page, "Emulators")
        # one page per kind: emulators, then launchers and tools (T.SIDE_LISTS)
        self.pages = {"emulator": self.emu_page}
        for kind, side in T.SIDE_LISTS.items():
            self.pages[kind] = ListPage(self, kind, [Entry(kind, k, c) for k, c in side["table"].items()])
            self.tabs.addTab(self.pages[kind], side["title"])
        self.settings_page = SettingsPage(self)
        self.tabs.addTab(self.settings_page, "Settings")
        wrap = QWidget()
        wrap.setObjectName("page")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 10, 10, 0)
        wl.addWidget(self.tabs)
        self.bottom = BottomPanel(self.job_action)
        bwrap = QWidget()
        bwrap.setObjectName("page")
        bl = QVBoxLayout(bwrap)
        bl.setContentsMargins(10, 4, 10, 8)
        bl.addWidget(self.bottom)
        split.addWidget(wrap)
        split.addWidget(bwrap)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([620, 220])
        v.addWidget(split, 1)
        self.setCentralWidget(central)

        b = self.bridge
        b.log.connect(self.bottom.log.appendPlainText)
        b.release_ready.connect(self.on_release)
        b.job_state.connect(self.bottom.job_state)
        b.file_start.connect(lambda j, *a: self._job_call(j, "file_start", *a))
        b.file_update.connect(lambda j, *a: self._job_call(j, "file_update", *a))
        b.file_status.connect(lambda j, *a: self._job_call(j, "file_status", *a))
        b.file_finish.connect(lambda j, *a: self._job_call(j, "file_finish", *a))
        b.entry_changed.connect(self.on_entry_changed)
        b.usage_ready.connect(self.on_usage)
        b.trim_done.connect(self.on_trim_done)
        b.move_done.connect(self.on_move_done)
        self.usage = {}
        b.verify_done.connect(self.on_verify_done)
        b.token_checked.connect(lambda ok, msg: self.settings_page.token_result(ok, msg))
        b.app_update.connect(self.on_app_update)
        b.definitions.connect(self.on_definitions)

        self.app_update_btn = face(QPushButton(""), "a")
        self.app_update_btn.hide()
        self.statusBar().addPermanentWidget(self.app_update_btn)   # not hidden by status messages
        self._manual_check = False
        self._app_update_url = ""
        self.app_update_btn.clicked.connect(lambda: open_url(QUrl(self._app_update_url)))

        self.reload_custom()
        self.update_status()
        QTimer.singleShot(400, self.auto_check)
        QTimer.singleShot(800, lambda: self.worker.measure([c.entry for c in self.all_cards()]))
        QTimer.singleShot(1500, self.check_remote)

    # -- helpers --
    def _job_call(self, job_id, method, *args):
        row = self.bottom.jobs.get(job_id)
        if row is not None and (method == "file_start" or args[0] in row.files):
            getattr(row, method)(*args)

    def all_cards(self):
        return [c for page in self.pages.values() for c in page.cards.values()]

    def card(self, eid):
        return self.page_of(eid).cards.get(eid)

    def page_of(self, eid):
        """The page an entry is on, from its id ("<kind>:<key>")."""
        return self.pages.get(eid.split(":", 1)[0], self.emu_page)

    def channels_of(self, entry):
        """The channels you follow for an entry: [False], [True] or [False, True]."""
        c = self.card(entry.id)
        return c.channels if c else [False]

    def nightly_of(self, entry):
        c = self.card(entry.id)
        return c.nightly if c else False

    def health(self, entry, nightly):
        st = self._health.get(T.status_key(entry.cfg, nightly))
        if st and st.get("fails", 0) >= T.FAIL_ALERT:
            return (f"This source failed {st['fails']} checks in a row since {st.get('since', '?')[:10]}"
                    + (f"; last worked {st['last_ok'][:10]}" if st.get("last_ok") else "")
                    + f".\nLast error: {st.get('error', '?')}")
        return ""

    def reload_health(self):
        self._health = T.load_status(self.cfg.root) if self.cfg.root else {}

    # -- settings --
    def sync_token_file(self):
        """The token is shared with the command line through T.token_file() (in the settings
        folder, never the download folder). A token put there - e.g. by the command line -
        wins; otherwise the app's own token is written there."""
        try:
            tok = T._read_token_file(T.token_file())
            if tok and tok != self.cfg["token"]:
                self.cfg["token"] = tok
                self.cfg.save()
            elif self.cfg["token"] and not tok:
                T.save_github_token(self.cfg["token"])
        except OSError as e:
            print(f"!! couldn't update {T.token_file()}: {e}")

    def apply_backend(self):
        """Pass the app's settings on to tracker (SETTINGS, the download folder's
        selection.json, the log file and the GitHub token), after any change."""
        cfg = self.cfg
        chosen = cfg.chosen
        if chosen and chosen.name == T.EMULATORS_DIR and T.is_emulators_folder(chosen):
            # Chosen before 1.3.0, when you picked the emulators folder itself. From now on the
            # setting is the folder above it, which holds emulators/, launchers/, tools/.
            cfg["root"] = str(chosen.parent)
            cfg.save()
            if hasattr(self, "settings_page"):
                self.settings_page.root_edit.setText(cfg["root"])
        # the main folder, and any folders of their own (Settings > Download location)
        T.FOLDERS.clear()
        if chosen:
            T.set_folders(cfg.chosen, {kind: cfg.get(key, "") for kind, key in T.FOLDER_SETTINGS.items()})
        root = cfg.root
        T.SETTINGS.update(cpu=list(T.CPU_TYPES), unpack=False, extras=[], retroarch_cores=False, layout="by_os")
        if root:
            sel = T.load_selection(root)
            if sel:
                T.SETTINGS.update(cpu=sel["cpu"], unpack=sel["unpack"], extras=sel["extras"],
                                  retroarch_cores=sel["retroarch_cores"], layout=sel["layout"])
            if self._log_root != root:
                try:
                    T.setup_log(root)
                    moved = T.upgrade_layout(root)        # older layouts: launchers, rom-tools/
                    self._log_root = root
                    if moved:                       # once the window is up (also in the Activity log)
                        QTimer.singleShot(0, lambda m=moved: QMessageBox.information(self, APP_NAME, m))
                except OSError as e:
                    print(f"!! can't use {root}: {e}")
        if cfg.get("unpack") is not None:
            T.SETTINGS["unpack"] = bool(cfg["unpack"])
        T.SETTINGS["hoard"] = cfg.get("collection", "normal") != "normal"
        T.SETTINGS["keep_archived"] = max(0, int(cfg["keep_archived"]))
        T.SETTINGS["jobs"] = max(1, int(cfg["jobs"]))
        T.POLICY["mode"] = "delete" if cfg["old_versions"] == "delete" else "archive"
        tok = cfg["token"].strip()
        T.GITHUB.update(token=tok, source="the GUI settings" if tok else "")
        self.reload_health()

    def switch_theme(self, key):
        """Change the colours now (and save the choice). The app-wide stylesheet and palette
        cover most of it; parts that took their colours when created are redrawn."""
        if key == CURRENT_THEME:
            return
        self.set_option("theme", apply_theme(key))
        app = QApplication.instance()
        app.setPalette(light_palette())
        app.setStyleSheet(stylesheet(*pick_font()))
        self.banner.update()
        for c in self.all_cards():
            c.recolor()
        for row in self.bottom.jobs.values():
            row.recolor()
        self.settings_page.recolor()

    def set_option(self, key, value):
        """Save one setting and apply it straight away."""
        self.cfg[key] = value
        self.cfg.save()
        self.apply_backend()
        if key == "show_trivia":
            self.banner.set_trivia(value)
        if key == "collection":
            for page in self.pages.values():
                page.update_collection()
                page.refresh_all()
        if key == "keep_archived":
            self.mirror_selection(keep_archived=int(value))
        if key in ("show_oses", "show_extras"):
            for c in self.all_cards():
                c.refresh()

    def set_unpack(self, on):
        """Turn "Unpack downloads" on or off. When turned on, offer to unpack the archives
        already downloaded."""
        self.set_option("unpack", bool(on))
        self.mirror_selection(unpack=bool(on))
        if not on or not self.cfg.root:
            return
        # offer to unpack what's already downloaded (current versions only, nothing downloaded)
        todo = []
        for c in self.all_cards():
            for nightly in c.channels:
                cached = self.store.get(c.entry.id, nightly)
                rel = cached and cached["rel"]
                records = channel_records(c.entry, self.cfg.root, nightly)
                if not rel or not records:
                    continue
                names = {a.name for a in rel.assets
                         if not a.extra and T.archive_stem(a.name)
                         and asset_state(c.entry, rel, a, records, self.cfg.root, nightly)[0] == "have"
                         and not records[T.asset_rel_path(c.entry.cfg, a, nightly)].get("unpacked")}
                if names:
                    todo.append((c.entry, nightly, names))
        if not todo:
            return
        n = sum(len(names) for _, _, names in todo)
        if QMessageBox.question(self, APP_NAME, f"Unpack the {n} archive(s) you've already downloaded "
                                f"({len(todo)} emulator(s)) now?\n\nNothing is downloaded.") \
                != QMessageBox.Yes:
            return
        for entry, nightly, names in todo:
            self.worker.enqueue(entry, nightly, names, "unpack downloaded files", exact=True)

    def mirror_selection(self, **values):
        """Keep emutracker.py's selection.json in step (only if it exists already)."""
        root = self.cfg.root
        p = root / T.SELECTION_FILE if root else None
        if not p or not p.exists():
            return
        try:
            data = json.loads(p.read_text())
            data.update(values)
            T.write_safely(p, json.dumps(data, indent=2))
        except (OSError, ValueError) as e:
            print(f"!! couldn't update {p}: {e}")

    def set_token(self, token):
        if token == self.cfg["token"]:
            return
        self.cfg["token"] = token
        self.cfg.save()
        self.apply_backend()
        try:
            T.save_github_token(token)      # shared with the command line
        except OSError as e:
            print(f"!! couldn't write {T.token_file()}: {e}")
        self.update_status()

    def set_root(self, path):
        """Use another download folder: create it if needed, then reload everything that lives
        there (selection, custom emulators, what's on disk, sizes)."""
        path = str(Path(path).expanduser()) if path else ""
        if path == self.cfg["root"]:
            return
        if path:
            try:
                Path(path).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, f"Can't use that folder:\n{e}")
                return
        self.cfg["root"] = path
        self.cfg.save()
        self.apply_backend()
        self.settings_page.root_edit.setText(path)
        self.reload_folders()

    def reload_folders(self):
        """After a download folder changed: reload everything that lives there (selection,
        custom emulators, what's on disk, sizes)."""
        self.settings_page.update_folder_hints()
        self.settings_page.token_edit.setText(self.cfg["token"])
        self.settings_page.unpack.blockSignals(True)       # may differ per download folder
        self.settings_page.unpack.setChecked(bool(T.SETTINGS["unpack"]))
        self.settings_page.unpack.blockSignals(False)
        self.settings_page.update_sel_note()
        self.reload_custom()
        for c in self.all_cards():
            c.refresh()
        self.usage = {}
        for c in self.all_cards():
            c.set_usage(0, 0)
        self.worker.measure([c.entry for c in self.all_cards()])
        self.update_status()

    def set_own_folder(self, kind, path):
        """Give the emulators, launchers or tools (kind "emulator" / "launcher" / "tool")
        a folder of their own, or use the default in the main folder again (path "").
        Offers to move what's already there."""
        key, title = T.FOLDER_SETTINGS[kind], FOLDER_WHAT[kind]
        path = str(Path(path).expanduser()) if path else ""
        edit = self.settings_page.own_edits[kind]
        if path == self.cfg.get(key, ""):
            edit.setText(path)
            return
        root = self.cfg.root
        old = T.folder_of(root, kind) if root else None
        if path:
            try:
                Path(path).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, f"Can't use that folder:\n{e}")
                edit.setText(self.cfg.get(key, ""))
                return
        self.cfg[key] = path
        self.cfg.save()
        self.apply_backend()
        edit.setText(path)
        root = self.cfg.root
        new = T.folder_of(root, kind) if root else None
        if old and new and old.resolve() != new.resolve() and old.is_dir() and any(old.iterdir()):
            names = sorted(d.name for d in old.iterdir() if d.is_dir() and not d.name.startswith("_"))
            if QMessageBox.question(
                    self, APP_NAME,
                    f"Move the {title} you already have to the new folder?\n\n"
                    f"From: {old}\nTo:   {new}\n\n{', '.join(names) or 'Old versions only'}\n\n"
                    "If you don't, they stay where they are and the app no longer sees them.") \
                    == QMessageBox.Yes:
                self.statusBar().showMessage(f"Moving the {title} to {new}...")
                self.worker.move_folder(kind, old, new)
                return
        self.after_folder_change(kind)

    def on_move_done(self, kind, moved, problems):
        """A folder finished moving (set_own_folder)."""
        if problems:
            QMessageBox.warning(self, APP_NAME, f"Moved {moved} item(s), but not everything:\n\n"
                                + "\n".join(problems[:10]) + ("\n..." if len(problems) > 10 else ""))
        else:
            self.statusBar().showMessage(f"Moved the {FOLDER_WHAT[kind]} ({moved} item(s)).", 10000)
        self.after_folder_change(kind)

    def after_folder_change(self, kind):
        """Catch up after one kind's folder changed. The emulators folder also holds the
        saved selection, custom emulators and source health, so that reloads everything."""
        self.settings_page.update_folder_hints()
        if kind == "emulator":
            self.apply_backend()             # the log and settings from the new folder
            self.reload_folders()
        else:
            self.refresh_kind(kind)

    def refresh_kind(self, kind):
        """Redraw one page's cards after its folder changed, and measure them again."""
        cards = list(self.pages[kind].cards.values())
        for c in cards:
            c.refresh()
        self.worker.measure([c.entry for c in cards])

    def ensure_root(self):
        if self.cfg.root:
            return True
        QMessageBox.information(self, APP_NAME, "First, choose the folder downloads are saved in. "
                                                f"The {T.EMULATORS_DIR}, {T.LAUNCHERS_DIR} and "
                                                f"{T.TOOLS_DIR} folders are made inside it.\n"
                                                "(You can change it later under Settings.)")
        d = pick_directory(self, "Choose the download folder", str(Path.home()))
        if not d:
            return False
        self.set_root(d)
        return bool(self.cfg.root)

    def update_status(self):
        """The permanent part of the status bar: GitHub token, download folder, space used."""
        root = self.cfg.chosen
        tok = "GitHub token: set" if self.cfg["token"] else "GitHub token: none (60 checks/hour)"
        if not hasattr(self, "_perm"):
            self._perm = QLabel()
            self._perm.setObjectName("muted")
            self.statusBar().addPermanentWidget(self._perm)
        used, usage = "", getattr(self, "usage", {})
        if root and usage:
            cur = sum(c for c, _a in usage.values())
            arch = sum(a for _c, a in usage.values())
            used = f"   ·   Using {T.human(cur + arch)}" + (f" ({T.human(arch)} old versions)" if arch else "")
        self._perm.setText(f"{tok}   ·   Saving to: {root or 'not set yet'}{used}  ")

    # -- favourites / hiding --
    def _toggle_in(self, key, entry):
        ids = self.cfg[key]
        if entry.id in ids:
            ids.remove(entry.id)
        else:
            ids.append(entry.id)
        self.cfg.save()
        page = self.page_of(entry.id)
        page.cards[entry.id].refresh()
        page.resort()

    def toggle_favorite(self, entry):
        self._toggle_in("favorites", entry)

    def toggle_hidden(self, entry):
        self._toggle_in("hidden", entry)

    # -- download queue: pause / resume / cancel --
    def job_action(self, job_id, action):
        """A job row's button was pressed: pause, resume or cancel that download."""
        row = self.bottom.jobs.get(job_id)
        if row is None:
            return
        if action == "resume":
            self.worker.resume(job_id)
            self.bottom.remove_row(job_id)
        elif action == "cancel" and row.status == "paused":
            self.worker.discard_partial(job_id)
            row.set_state("cancelled", "")
            self.bottom.update_summary()
        else:
            self.worker.stop(job_id, action)
            row.state.setText("PAUSING..." if action == "pause" else "CANCELLING...")

    # -- export / import --
    EXPORT_KEYS = {"keep_archived": int, "old_versions": str, "show_oses": list, "show_extras": bool,
                   "jobs": int, "channels": dict, "unpack": (bool, type(None)), "favorites": list,
                   "hidden": list, "theme": str}

    def change_data_location(self, folder, token, cache):
        """Settings > App data > Apply and restart: copy the app's data to the chosen place
        ("" = this computer), point T.DATA_POINTER at it, then restart to use it."""
        home = T.default_app_dirs()[0]
        folder = str(Path(folder).expanduser()) if folder else ""
        if folder and Path(folder).resolve() == home.resolve():
            folder = ""                                   # that IS this computer's folder
        if not folder:
            token = cache = "computer"
        old = T.data_location()
        if {"folder": folder, "token": token, "cache": cache} == old and not T.DATA_FALLBACK:
            self.statusBar().showMessage("The app data is already there - nothing to change.", 6000)
            return
        if any(not r.done for r in self.bottom.jobs.values()):
            QMessageBox.information(self, APP_NAME, "Emu Tracker restarts to use the new place. "
                                    "Let the downloads finish (or cancel them) first.")
            return
        dest = Path(folder) if folder else home
        token_away = bool(folder) and token == "data"
        if token_away and not (old["folder"] and old["token"] == "data" and Path(old["folder"]).expanduser() == dest):
            box = QMessageBox(QMessageBox.Warning, APP_NAME, "Keep the GitHub token with the app data?")
            box.setInformativeText(
                f"It will be saved in {dest}.\n\n"
                "External drives and network shares often can't keep a file private: anyone who can open "
                "that folder, or who has the drive, can read the token and use it as you. A token made "
                "with Create token can only read public repositories, but it is still yours.\n\n"
                "Keep it on this computer unless you need it to move with the settings.")
            keep = box.addButton("Keep it on this computer", QMessageBox.RejectRole)
            box.addButton("Move it anyway", QMessageBox.AcceptRole)
            box.setDefaultButton(keep)
            box.exec()
            if box.clickedButton() is keep:
                token, token_away = "computer", False
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't use {dest}:\n{e}")
            return
        use_existing = False
        if (dest / "gui.json").is_file() and dest.resolve() != CONFIG_DIR.resolve():
            box = QMessageBox(QMessageBox.Question, APP_NAME, f"{dest} already has Emu Tracker settings.")
            box.setInformativeText("They may be from another computer, or from before. Use the settings "
                                   "that are there, or replace them with the ones you're using now?")
            use = box.addButton("Use them", QMessageBox.AcceptRole)
            replace = box.addButton("Replace them", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() not in (use, replace):
                return
            use_existing = box.clickedButton() is use
        new_cache = dest / "cache" if (folder and cache == "data") else T.default_app_dirs()[1]
        old_token = T.token_file()
        new_token = (dest if token_away else home) / T.TOKEN_FILE
        try:
            if not use_existing:
                data = dict(self.cfg)
                if folder and not token_away:
                    data.pop("token", None)       # the token stays on this computer
                T.write_safely(dest / "gui.json", json.dumps(data, indent=2), private=True)
                if USER_ICON_DIR.is_dir():
                    shutil.copytree(USER_ICON_DIR, dest / "icons", dirs_exist_ok=True)
            if self.cfg["token"] and new_token != old_token and not (use_existing and new_token.is_file()):
                T._write_private(new_token, T.TOKEN_TEMPLATE + self.cfg["token"] + "\n")
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't copy the app data to {dest}:\n{e}\n\nNothing was changed.")
            return
        if new_cache.resolve() != CACHE_DIR.resolve() and CACHE_DIR.is_dir():
            try:                                   # only a cache: if it fails it is rebuilt
                shutil.copytree(CACHE_DIR, new_cache, dirs_exist_ok=True)
            except (OSError, shutil.Error) as e:
                print(f"!! couldn't copy the cache to {new_cache}: {e}")
        T.save_data_location(folder, token, cache)
        # a token left on a drive or share it no longer belongs on: remove it
        if new_token != old_token and old_token.parent.resolve() != home.resolve():
            with contextlib.suppress(OSError):
                old_token.unlink()
        QMessageBox.information(self, APP_NAME, "Emu Tracker will restart now to use "
                                + (str(dest) if folder else "this computer's folder") + ".")
        self.restart_app()

    def restart_app(self):
        """Start a new Emu Tracker and close this one (e.g. after the data folder changed: the
        folders are read once, at start). If it can't be started, ask the user to do it."""
        from PySide6.QtCore import QProcess
        proc = QProcess()
        if os.environ.get("APPIMAGE"):                    # the AppImage file itself
            proc.setProgram(os.environ["APPIMAGE"])
            proc.setArguments(sys.argv[1:])
            _clean_process_env(proc)
        elif getattr(sys, "frozen", False):               # PyInstaller builds (Windows, macOS)
            proc.setProgram(sys.executable)
            proc.setArguments(sys.argv[1:])
        else:                                            # from source, .deb / .rpm / Nix ...
            proc.setProgram(sys.executable)
            proc.setArguments([str(Path(sys.argv[0]).resolve()), *sys.argv[1:]])   # emutracker_gui.py
        started = proc.startDetached()
        if not (started[0] if isinstance(started, tuple) else started):
            QMessageBox.information(self, APP_NAME, "Please open Emu Tracker again to finish.")
        self.close()

    def export_settings(self):
        """Save settings, favourites, custom emulators and the download location to a JSON file
        (to set up another computer the same way); the GitHub token too if that box is ticked."""
        path = pick_json_file(self, "Export settings", str(Path.home() / "emutracker-settings.json"), save=True)
        if not path:
            return
        data = {"app": APP_ID, "format": 1, "app_version": __version__,
                "exported": time.strftime("%Y-%m-%d %H:%M"),
                "settings": {k: self.cfg.get(k) for k in self.EXPORT_KEYS},
                "download_location": self.cfg["root"],
                # folders of their own for the emulators / launchers / tools, if they have them
                "own_folders": {key: self.cfg.get(key, "") for key in T.FOLDER_SETTINGS.values()},
                # custom entries: "custom_emulators", "custom_launchers", "custom_tools"
                **{T.CUSTOM_FILES[kind].removesuffix(".json"):
                   {k: {kk: vv for kk, vv in v.items() if kk not in T._CUSTOM_ADDED} for k, v in entries.items()}
                   for kind, entries in self.custom.items()}}
        if self.settings_page.export_token.isChecked() and self.cfg["token"]:
            data["github_token"] = self.cfg["token"]
        try:
            Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
            if "github_token" in data:
                os.chmod(path, 0o600)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't save the file:\n{e}")
            return
        self.statusBar().showMessage(f"Settings exported to {path}", 8000)

    def import_settings(self):
        """Load a file made by export_settings: settings, favourites, custom emulators and
        (if wanted) the download location and GitHub token."""
        path = pick_json_file(self, "Import settings", str(Path.home()))
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if data.get("app") not in (APP_ID, *OLD_APP_IDS) or not isinstance(data.get("settings"), dict):
                raise ValueError("this isn't an Emu Tracker settings file")
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't import {path}:\n{e}")
            return
        done = []
        for k, typ in self.EXPORT_KEYS.items():
            v = data["settings"].get(k)
            if k in data["settings"] and isinstance(v, typ) and not (typ is int and isinstance(v, bool)):
                self.cfg[k] = v
        done.append("settings, favourites and hidden entries")
        loc = data.get("download_location") or ""
        if loc and not self.cfg["root"] and Path(loc).expanduser().is_dir():
            self.cfg["root"] = loc
            done.append(f"download location ({loc})")
            # with it, any folders of their own (where they exist on this computer)
            for key, folder in (data.get("own_folders") or {}).items():
                if key in T.FOLDER_SETTINGS.values() and isinstance(folder, str) and folder \
                        and Path(folder).expanduser().is_dir():
                    self.cfg[key] = folder
                    done.append(f"{key.split('_')[0]} folder ({folder})")
        self.cfg.save()
        if isinstance(data.get("github_token"), str) and data["github_token"].strip():
            self.set_token(data["github_token"].strip())
            done.append("GitHub token")
        for kind, file in T.CUSTOM_FILES.items():          # custom emulators, launchers, tools
            customs = data.get(file.removesuffix(".json")) or {}
            if isinstance(customs, dict) and customs and self.ensure_root():
                merged = dict(self.custom.get(kind, {}))
                merged.update({k: v for k, v in customs.items() if isinstance(v, dict)})
                T.save_custom(self.cfg.root, kind, merged)
                done.append(f"{len(customs)} custom {T.CUSTOM_WHAT[kind]}(s)")
        # rebuild everything from the imported settings
        self.apply_backend()
        self.reload_custom()
        idx = self.tabs.indexOf(self.settings_page)
        self.tabs.removeTab(idx)
        self.settings_page.deleteLater()
        self.settings_page = SettingsPage(self)
        self.tabs.insertTab(idx, self.settings_page, "Settings")
        self.tabs.setCurrentIndex(idx)
        for page in self.pages.values():
            for c in page.cards.values():
                c.channel.blockSignals(True)
                mode = self.cfg["channels"].get(c.entry.id, "stable")
                c.channel.setCurrentIndex(CHANNEL_MODES.index(mode) if mode in CHANNEL_MODES else 0)
                c.channel.blockSignals(False)
                c.refresh()
            page.resort()
        self.update_status()
        QMessageBox.information(self, APP_NAME, "Imported: " + ", ".join(done) + ".")

    # -- app updates + emulator list from GitHub (once APP_REPO is set) --
    def load_cached_definitions(self):
        try:
            data = json.loads(DEFS_CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self._apply_definitions(data, quiet=True)

    def check_remote(self, manual=False):
        """Check (once a day, or now if manual) for a new Emu Tracker and an updated emulator list."""
        repo = app_repo()
        if not repo:
            return
        if not manual and time.time() - self.cfg.get("last_remote_check", 0) < REMOTE_CHECK_EVERY:
            return
        self._manual_check = manual
        self.cfg["last_remote_check"] = time.time()
        self.cfg.save()
        if manual:
            self.settings_page.update_msg.setText("Checking...")
        self.worker.check_app_update(repo)
        self.worker.fetch_definitions(repo)

    def on_app_update(self, tag, url, err):
        """Result of the app-update check: show the "new version available" button if there's one."""
        msg_label = self.settings_page.update_msg
        if err:
            if self._manual_check:
                msg_label.setText(f"Couldn't check: {_esc(err)}")
            return
        if tag and version_tuple(tag) > version_tuple(__version__):
            self._app_update_url = url or f"https://github.com/{app_repo()}/releases/latest"
            self.app_update_btn.setText(f"⬆ Emu Tracker {tag.lstrip('v')} is available")
            self.app_update_btn.show()
            msg_label.setText(f"Version {_esc(tag.lstrip('v'))} is available - "
                              f"<a href='{_esc(self._app_update_url)}'>download page</a>")
        elif self._manual_check:
            msg_label.setText(f"You have the latest version ({__version__}).")

    def on_definitions(self, data, err):
        """An updated emulator list arrived: apply it, and save it for the next start."""
        if err:
            print(f"(emulator list update failed: {err})")
            return
        added, changed = self._apply_definitions(data)
        if added or changed:
            try:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                DEFS_CACHE.write_text(json.dumps(data), encoding="utf-8")
            except OSError:
                pass
            self.statusBar().showMessage(f"Emulator list updated: {len(added)} new, {len(changed)} changed.", 15000)

    def _apply_definitions(self, data, quiet=False):
        """Merge a downloaded emulator list. Returns (added ids, changed ids)."""
        if not T.definitions_usable(data):          # too new, or older than this version
            return [], []
        try:
            added, changed, problems = T.apply_definitions(data)
        except ValueError as e:
            print(f"(emulator list ignored: {e})")
            return [], []
        for p in problems:
            print(f"(emulator list: skipped {p})")
        if quiet or not hasattr(self, "emu_page"):
            return added, changed
        tables = [("emulator", T.EMULATORS)] + [(kind, side["table"]) for kind, side in T.SIDE_LISTS.items()]
        for key in added + changed:
            for kind, table in tables:
                page = self.pages[kind]
                if key in table and not table[key].get("custom"):
                    entry = Entry(kind, key, table[key])
                    page.remove_entry(entry.id)          # rebuilt with the new definition
                    page.add_entry(entry)
                    if key in changed:
                        for ch in self.channels_of(entry):
                            self.worker.fetch(entry, ch)
        return added, changed

    # -- custom emulators, launchers and tools --
    def reload_custom(self):
        """(Re)load the custom entries of every kind from the emulators folder and show
        their cards. self.custom = {kind: {key: cfg}}."""
        for kind, entries in self.custom.items():
            for key in entries:
                T.table_for(kind).pop(key, None)
                self.pages[kind].remove_entry(f"{kind}:{key}")
        self.custom = T.load_custom_emulators(self.cfg.root) if self.cfg.root else {}
        for kind, entries in self.custom.items():
            for key, cfg in entries.items():
                self.pages[kind].add_entry(Entry(kind, key, cfg))

    def add_custom(self, kind="emulator"):
        """"+ Custom": ask for the emulator / launcher / tool, save it in its custom file
        (custom_emulators.json...) and show its card."""
        if not self.ensure_root():
            return
        dlg = CustomDialog(self, kind)
        if dlg.exec() != QDialog.Accepted or not dlg.result_cfg:
            return
        cfg = dlg.result_cfg
        try:
            key = T.add_custom_emulator(self.cfg.root, cfg, kind)
        except ValueError:
            QMessageBox.warning(self, APP_NAME, f"There is already an entry called {cfg['name']}. "
                                                "Pick another name (each gets its own folder).")
            return
        self.reload_custom()
        page = self.pages[kind]
        card = page.cards.get(f"{kind}:{key}")
        if card:
            self.tabs.setCurrentWidget(page)
            card.toggle()
            QTimer.singleShot(100, lambda: page.scroll.ensureWidgetVisible(card))

    def remove_custom(self, entry):
        """A custom entry's Remove button: take it off the list (its files stay on disk)."""
        if QMessageBox.question(self, APP_NAME, f"Remove {entry.name} from the list?\n\n"
                                "Files you downloaded for it stay on disk.") != QMessageBox.Yes:
            return
        entries = self.custom.get(entry.kind, {})
        entries.pop(entry.key, None)
        T.save_custom(self.cfg.root, entry.kind, entries)
        T.table_for(entry.kind).pop(entry.key, None)
        self.pages[entry.kind].remove_entry(entry.id)

    # -- actions --
    def queue_files(self, entry, nightly, assets):
        if not self.ensure_root():
            return
        for a in assets:
            self.worker.enqueue(entry, nightly, {a.name}, f"{a.os}: {a.name}")

    @property
    def hoarding(self):
        return self.cfg.get("collection", "normal") != "normal"

    def all_marker(self):
        return ALL_WITH_EXTRAS if self.cfg.get("collection") == "hoard" else ALL_FILES

    def channels_for(self, entry):
        """Which channels Download all covers: the one you follow, or (data hoard) stable +
        nightly / pre-release where the source has one."""
        if self.hoarding:
            return [False] + ([True] if entry.nightly_ok else [])
        return self.channels_of(entry)

    def download_estimate(self, entry, nightly, rel=None, records=None):
        """(files still to download, their size in bytes, known?) for "Download all" of one
        entry and channel, from the cached release. known is False if it hasn't been checked."""
        if rel is None:
            cached = self.store.get(entry.id, nightly)
            rel = cached and cached["rel"]
        if not rel:
            return 0, 0, False
        root = self.cfg.root
        if records is None:
            records = channel_records(entry, root, nightly)
        names = all_file_names(rel, set(self.cfg["show_oses"]), extras=self.cfg.get("collection") == "hoard")
        todo = [a for a in rel.assets if a.name in names
                and not (root and asset_state(entry, rel, a, records, root, nightly)[0] == "have")]
        self._unsized = getattr(self, "_unsized", 0) + sum(1 for a in todo if not a.size)
        return len(todo), sum(a.size or 0 for a in todo), True

    def download_all(self, entries, confirm=True, channels=None):
        """Queue every build of the latest release of each entry. Data hoard modes: every
        emulator, launcher and tool, stable and nightly, (hoard) with extras."""
        if not self.ensure_root():
            return
        mode = self.cfg.get("collection", "normal")
        if self.hoarding and confirm:            # everything, from every tab
            hidden = set(self.cfg["hidden"])
            entries = [c.entry for c in self.all_cards() if c.entry.id not in hidden]
        if not entries:
            return
        jobs = [(e, n) for e in entries for n in (channels if channels is not None else self.channels_for(e))]
        if confirm:
            files = size = unknown = 0
            self._unsized = 0
            for e, n in jobs:
                k, b, known = self.download_estimate(e, n)
                files, size, unknown = files + k, size + b, unknown + (not known)
            oses = ", ".join(o for o in T.ALL_OSES if o in self.cfg["show_oses"]) or "no operating systems"
            what = {"normal": "Download every build of",
                    "hoard_lite": "DATA HOARD LITE: download every stable and nightly build of",
                    "hoard": "DATA HOARD: download every stable and nightly build, plus extras, of"}[mode]
            extras_note = ("Extra files (source code, debug symbols, checksums...) are included."
                           if mode == "hoard" else
                           "Extra files (source code, debug symbols, checksums...) are skipped.")
            msg = (f"{what} {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} for {oses}?\n\n"
                   f"{extras_note} Files you already have are skipped.\n\n"
                   f"{files} file(s)" + (f", about {T.human(size)}" if size else ""))
            if self._unsized:
                msg += f" + {self._unsized} file(s) whose size the site doesn't publish"
            if unknown:
                msg += (f" - plus {unknown} release{'' if unknown == 1 else 's'} not checked yet "
                        f"(sizes unknown{', nightly builds mostly' if self.hoarding else ''})")
            msg += ".\n\nChange which operating systems are included under Settings > Show downloads for."
            if QMessageBox.question(self, APP_NAME, msg) != QMessageBox.Yes:
                return
        marker = self.all_marker()
        for e, n in jobs:
            label = "all builds" + (f" ({e.nightly_label})" if n else "") + (" + extras" if marker == ALL_WITH_EXTRAS else "")
            self.worker.enqueue(e, n, marker, label)

    def queue_update(self, entries):
        """UPDATE / Update all: download the newer versions of the files you have (in a hoard,
        everything the collection should hold)."""
        if self.hoarding:                        # a hoard is kept complete: new builds, nightlies, extras
            self.download_all(entries)
            return
        if not self.ensure_root():
            return
        root = self.cfg.root
        todo = [(e, n) for e in entries for n in self.channels_of(e) if channel_records(e, root, n)]
        if not todo:
            QMessageBox.information(self, APP_NAME, "Nothing downloaded here yet - expand an emulator "
                                                    "and download a file first.")
            return
        for e, n in todo:
            self.worker.enqueue(e, n, None, "update to latest" + (f" ({e.nightly_label})" if n else ""))

    def verify(self, kind="emulator"):
        """A tab's Verify files button: check that tab's files (see Worker.verify)."""
        what = FOLDER_WHAT[kind]
        if not self.cfg.root or not T.folder_of(self.cfg.root, kind).is_dir():
            QMessageBox.information(self, APP_NAME, f"No {what} downloaded yet - nothing to verify.")
            return
        self.bottom.setCurrentIndex(1)
        self.statusBar().showMessage(f"Verifying the {what}... (see the Activity log)")
        self.worker.verify(kind)

    def on_verify_done(self, kind, ok):
        self.update_status()
        if ok:
            QMessageBox.information(self, APP_NAME, f"All {T.CUSTOM_WHAT[kind]} files checked out OK.")
        else:
            QMessageBox.warning(self, APP_NAME, f"Some {T.CUSTOM_WHAT[kind]} files are missing or changed - "
                                                "the Activity log lists them.")

    def auto_check(self):
        entries = [c.entry for c in self.all_cards()]
        if not self.cfg["token"]:
            self.statusBar().showMessage("Tip: add a GitHub token under Settings, then press "
                                         "'Check for updates'.", 15000)
            return
        if time.time() - self.store.oldest([(e, n) for e in entries for n in self.channels_of(e)]) > AUTO_CHECK_AFTER:
            for page in self.pages.values():
                page.check_all()

    # -- signal handlers --
    def on_release(self, eid, nightly):
        self.reload_health()
        c = self.card(eid)
        if c and nightly in c.channels:
            c.refresh()
            self.page_of(eid).apply_filter()

    def on_icon(self, eid, data):
        c = self.card(eid)
        if c:
            c.set_icon(data)

    def set_own_icon(self, entry):
        """Right-click > Use my own icon...: pick an image, save it (square PNG) as this entry's
        own icon, and show it."""
        box = QMessageBox(QMessageBox.Information, APP_NAME, f"Choose an icon for {entry.name}.")
        box.setInformativeText(OWN_ICON_HELP)
        go = box.addButton("Choose image...", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        path = pick_file(self, f"Icon for {entry.name}", str(Path.home()), "Images", image_patterns())
        if not path:
            return
        try:
            data, too_small = make_own_icon(Path(path).read_bytes())
            USER_ICON_DIR.mkdir(parents=True, exist_ok=True)
            own_icon_path(entry).write_bytes(data)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't use {path} as an icon:\n{e}")
            return
        self.on_icon(entry.id, data)
        self.statusBar().showMessage(f"Using your own icon for {entry.name} ({own_icon_path(entry)})", 8000)
        if too_small:
            QMessageBox.information(self, APP_NAME, f"That image is smaller than {OWN_ICON_MIN} x "
                                    f"{OWN_ICON_MIN} pixels, so the icon may look blurry on "
                                    f"high-resolution screens. It's used anyway.")

    def remove_own_icon(self, entry):
        """Right-click > Remove my own icon: go back to the downloaded icon (or the letter tile)."""
        try:
            own_icon_path(entry).unlink(missing_ok=True)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't remove {own_icon_path(entry)}:\n{e}")
            return
        c = self.card(entry.id)
        if c:
            c.clear_icon()
            data = self.worker.icon(entry)                   # cached, or fetched and sent later
            if data:
                c.set_icon(data)

    def on_usage(self, sizes):
        self.usage.update(sizes)
        for eid, (cur, arch) in sizes.items():
            c = self.card(eid)
            if c:
                c.set_usage(cur, arch)
        self.update_status()

    def trim_archives(self):
        """Apply the keep-last-N limit to every emulator now, after saying what it frees."""
        if not self.ensure_root():
            return
        keep = int(self.cfg["keep_archived"])
        if not keep:
            QMessageBox.information(self, APP_NAME, "'Versions to keep' is set to All, so there's nothing "
                                    "to remove. Set a number first.")
            return
        if any(not r.done for r in self.bottom.jobs.values()):
            QMessageBox.information(self, APP_NAME, "Wait until the downloads have finished, then try again.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n, freed = T.trim_archives(self.cfg.root, keep, dry_run=True)
        finally:
            QApplication.restoreOverrideCursor()
        if not n:
            QMessageBox.information(self, APP_NAME, f"Every _archive folder already has {keep} old "
                                    f"version(s) or fewer. Nothing to remove.")
            return
        if QMessageBox.question(self, APP_NAME, f"Remove {n} old version(s) from the _archive folders, "
                                f"freeing {T.human(freed)}?\n\nThe newest {keep} old version(s) of each "
                                f"emulator are kept. This can't be undone.") != QMessageBox.Yes:
            return
        self.settings_page.trim_btn.setEnabled(False)
        self.worker.trim(keep)

    def on_trim_done(self, n, freed):
        self.settings_page.trim_btn.setEnabled(True)
        if n < 0:
            QMessageBox.warning(self, APP_NAME, "Couldn't remove every old version - see the Activity log.")
        else:
            self.statusBar().showMessage(f"Removed {n} old version(s), freed {T.human(freed)}", 10000)
        self.worker.measure([c.entry for c in self.all_cards()])

    def on_entry_changed(self, eid):
        self.reload_health()
        c = self.card(eid)
        if c:
            c.refresh()
            self.worker.measure([c.entry])
            self.page_of(eid).apply_filter()

    def closeEvent(self, ev):
        """On closing: ask first if downloads are still running, then stop the background work."""
        active = [r for r in self.bottom.jobs.values() if not r.done]
        if active and QMessageBox.question(
                self, APP_NAME, f"{len(active)} download(s) still running. Quit anyway?\n"
                                "Partial downloads resume next time.") != QMessageBox.Yes:
            ev.ignore()
            return
        sys.stdout = sys.__stdout__
        for pool in (self.worker.fetch_pool, self.worker.job_pool, self.worker.icon_pool):
            pool.shutdown(wait=False, cancel_futures=True)
        ev.accept()
        os._exit(0)      # don't wait for downloads still running in worker threads


USAGE = f"""{APP_NAME} {__version__}

Usage:
  emutracker                  start the app
  emutracker cli [OPTIONS]    run the command line (what emutracker.py runs), e.g.
                              emutracker cli --dir ~/Emulators --check
  emutracker --version        show the version
"""


def check_data_folder():
    """At start: if the app's data was moved to a folder that isn't there now (drive not
    connected, NAS offline...), say so: try again, use this computer's settings this time
    (T.DATA_FALLBACK), or quit (False)."""
    while (missing := T.data_folder_missing()):
        box = QMessageBox(QMessageBox.Warning, APP_NAME,
                          f"Emu Tracker keeps its settings in\n{missing}\nbut that folder isn't there.")
        box.setInformativeText("Is the drive connected, or the network share available?\n\n"
                               "Using this computer's settings is for this time only: next time Emu "
                               "Tracker looks for the folder again. To stop using it, choose "
                               "Settings > App data > This computer.")
        retry = box.addButton("Try again", QMessageBox.AcceptRole)
        local = box.addButton("Use this computer's settings", QMessageBox.ActionRole)
        box.addButton("Quit", QMessageBox.RejectRole)
        box.setDefaultButton(retry)
        box.exec()
        if box.clickedButton() is retry:
            continue
        if box.clickedButton() is local:
            T.DATA_FALLBACK = True
            set_data_dirs()
            return True
        return False
    return True


def main():
    """Start the app: handle --version / --help / cli, pick the desktop's file dialogs, then build
    the window and run until it's closed."""
    args = sys.argv[1:]
    if args[:1] in (["--version"], ["-V"]):
        print(f"{APP_NAME} {__version__}")
        return
    if args[:1] in (["--help"], ["-h"]):
        print(USAGE)
        return
    T.upgrade_app_dirs()                     # settings folders from before 1.7.0 (once)
    set_data_dirs()                          # (the same paths; read again after the move)
    if args[:1] == ["cli"]:                  # the bundled builds can't run emutracker.py directly
        sys.argv = ["emutracker cli"] + args[1:]
        try:
            T.main()
        except KeyboardInterrupt:
            sys.exit(130)
        return
    # Use the desktop's own file dialogs instead of Qt's built-in one (see choose_platform_theme).
    choose_platform_theme()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)          # Wayland: match the window to emutracker.desktop
    icon = resource("emutracker.png")
    if icon:
        app.setWindowIcon(QIcon(str(icon)))
    app.setStyle("Fusion")
    head, body = pick_font()

    def style_app():
        apply_theme(Config().get("theme", DEFAULT_THEME))
        app.setPalette(light_palette())     # keep everything light, even under a dark system theme
        app.setStyleSheet(stylesheet(head, body))
    style_app()
    if not check_data_folder():
        return
    if T.DATA_FALLBACK:
        style_app()                         # this computer's settings may have another theme
    win = MainWindow(QFont(head))
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
