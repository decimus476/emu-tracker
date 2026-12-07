# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Where the app keeps its settings and cache (Settings > App data)."""
import contextlib
import json
import os
import platform
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


APP_DIR_NAME = "emutracker"
# The folders' name before 1.7.0: "Emu Tracker" on Windows and macOS, "emu-tracker" on Linux
OLD_APP_DIR_NAME = "Emu Tracker" if sys.platform in ("win32", "darwin") else "emu-tracker"


def _os_app_dirs(name):
    """(settings folder, cache folder) called `name`, in this OS's usual places."""
    home = Path.home()
    if sys.platform == "win32":
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return roaming / name, local / name / "cache"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / name, home / "Library" / "Caches" / name
    return (Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / name,
            Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / name)


def move_old_app_dirs(pairs):
    """Rename folders from before 1.7.0 to their new names: [(old, new), ...]. Only when the
    old one exists and the new one doesn't; a folder left empty by the move (Windows keeps the
    cache inside "Emu Tracker") is removed. Returns the folders moved."""
    moved = []
    for old, new in pairs:
        if not old.is_dir() or new.exists():
            continue
        try:
            new.parent.mkdir(parents=True, exist_ok=True)
            old.rename(new)
            moved.append(new)
        except OSError as e:
            print(f"(couldn't move {old} to {new}: {e} - starting with empty settings there)")
            continue
        if old.parent.name == OLD_APP_DIR_NAME:
            with contextlib.suppress(OSError):
                old.parent.rmdir()                  # only if empty
    return moved


def default_app_dirs():
    """(settings folder, cache folder) on this computer, in each OS's usual place:
    Linux    ~/.config/emutracker                        ~/.cache/emutracker   (XDG_* respected)
    Windows  %APPDATA%\\emutracker                       %LOCALAPPDATA%\\emutracker\\cache
    macOS    ~/Library/Application Support/emutracker   ~/Library/Caches/emutracker"""
    return _os_app_dirs(APP_DIR_NAME)


def upgrade_app_dirs():
    """Move this computer's settings and cache folders from their names before 1.7.0. Called
    at the start of a real run of the app or the command line - never just for looking the
    folders up (--version, --help, tests, scripts), so nothing moves by accident."""
    return move_old_app_dirs(zip(_os_app_dirs(OLD_APP_DIR_NAME), _os_app_dirs(APP_DIR_NAME)))


# Where the app keeps its data. By default everything is on this computer (default_app_dirs).
# The app can keep it somewhere else instead - e.g. with the collection on an external drive
# or NAS, so another computer picks up the same settings. Where it went is written in a small
# file that always stays in this computer's settings folder (it can't be kept with the data:
# it's how the data is found):
#   data_location.json  {"folder": "<path>" or "" (this computer),
#                        "token": "computer" | "data",   where the GitHub token is kept
#                        "cache": "computer" | "data"}   where release info and icons are cached
# The token stays on this computer unless chosen otherwise: shared drives often can't keep a
# file private.
DATA_POINTER = "data_location.json"
DATA_DEFAULTS = {"folder": "", "token": "computer", "cache": "computer"}
DATA_IN_COLLECTION = "app-data"     # "With my collection": <main download folder>/app-data
DATA_FALLBACK = False               # True: the data folder isn't there; this run uses this computer's


def data_location():
    """The app's data location (see DATA_POINTER), with defaults filled in."""
    loc = dict(DATA_DEFAULTS)
    try:
        saved = json.loads((default_app_dirs()[0] / DATA_POINTER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return loc
    if isinstance(saved, dict):
        if isinstance(saved.get("folder"), str):
            loc["folder"] = saved["folder"].strip()
        for key in ("token", "cache"):
            if saved.get(key) in ("computer", "data"):
                loc[key] = saved[key]
    return loc


def save_data_location(folder, token="computer", cache="computer"):
    """Choose where the app keeps its data ("" = this computer). Only writes the pointer:
    moving the files is the app's job (it copies them first, then restarts)."""
    loc = {"folder": str(folder or ""), "token": token, "cache": cache}
    _common.write_safely(default_app_dirs()[0] / DATA_POINTER, json.dumps(loc, indent=2) + "\n")


def data_folder():
    """The folder chosen for the app's data, or None when it's this computer's (the default,
    or for this run only, because the chosen folder isn't there - DATA_FALLBACK)."""
    folder = data_location()["folder"]
    if not folder or DATA_FALLBACK:
        return None
    return Path(folder).expanduser()


def data_folder_missing():
    """The data folder that was chosen, if it isn't there now (drive not connected, NAS
    offline...); else None."""
    folder = data_location()["folder"]
    if folder and not Path(folder).expanduser().is_dir():
        return Path(folder).expanduser()
    return None


def app_dirs():
    """(settings folder, cache folder) the app uses: this computer's (default_app_dirs), or
    the chosen data folder, with the cache in its cache/ folder if that was chosen too."""
    settings, cache = default_app_dirs()
    folder = data_folder()
    if folder is not None:
        settings = folder
        if data_location()["cache"] == "data":
            cache = folder / "cache"
    return settings, cache



def token_create_url():
    """GitHub's page for a new fine-grained token, filled in for Emu Tracker: a name (with this
    computer's, as token names must be unique), a description and an expiry of a year. GitHub's
    defaults do the rest: public repositories, read-only, no permissions."""
    name = f"Emu Tracker ({platform.node() or 'this computer'})"[:40]
    query = urllib.parse.urlencode({"name": name, "expires_in": 366,
                                    "description": "Emu Tracker: checks emulator releases (read-only)"})
    return f"https://github.com/settings/personal-access-tokens/new?{query}"

def token_kept_apart():
    """True when the settings are away from this computer but the token stays here - then the
    app must not keep a copy of the token in its settings file (gui.json) either."""
    return data_folder() is not None and data_location()["token"] == "computer"


def app_folder_setting(key="root"):
    """A folder chosen in the desktop app (its gui.json), or None if it has none: "root" =
    the main download folder; FOLDER_SETTINGS = folders of their own."""
    try:
        path = json.loads((app_dirs()[0] / "gui.json").read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    return Path(path).expanduser() if isinstance(path, str) and path.strip() else None


def app_download_folder():
    """The download folder chosen in the desktop app, or None if it has none."""
    return app_folder_setting("root")


from . import common as _common  # noqa: E402,F401  (used inside functions; imported last)
