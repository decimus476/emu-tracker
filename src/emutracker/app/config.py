# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Where the app keeps its files; Config (gui.json) and its defaults."""
from __future__ import annotations

import json
from pathlib import Path


HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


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
            "hidden": [], "last_remote_check": 0,
            # The Follow tab: the entries you follow (None = not chosen yet: on the first start
            # of 1.9.0 everything you hadn't hidden), and which Linux package types and CPU types
            # Download all / data hoards fetch ("hidden" is only read for that first start)
            "followed": None, "formats": list(T.LINUX_FORMATS), "cpu": list(T.CPU_TYPES),
            "collection": "normal",      # normal / hoard_lite / hoard - what Download all / Update all cover
            "show_trivia": True,         # retro trivia in the banner
            "theme": "snes"}             # colour theme (THEMES)
# The rows under Settings > Download location: their titles and default folder names
FOLDER_TITLES = {"emulator": "Emulators", **{k: s["title"] for k, s in T.SIDE_LISTS.items()}}
FOLDER_DIRS = {"emulator": T.EMULATORS_DIR, **{k: s["dir"] for k, s in T.SIDE_LISTS.items()}}
FOLDER_WHAT = {"emulator": "emulators", **{k: s["what"] for k, s in T.SIDE_LISTS.items()}}   # in messages

COLLECTIONS = {
    "normal": ("Normal", "Download all",
               "Download all / Update all cover the channel you chose for each project you follow on "
               "the current tab, without extra files."),
    "hoard_lite": ("Data hoard lite", "Hoard lite",
                   "Download all / Update all cover every emulator, launcher AND tool you follow, stable "
                   "AND nightly builds, without extra files."),
    "hoard": ("Data hoard", "Hoard everything",
              "Download all / Update all cover every emulator, launcher and tool you follow, stable and "
              "nightly builds, PLUS extra files (source code, debug symbols, checksums, libretro cores, "
              "servers...)."),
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
        self.take_formats(self.get("formats"), self.get("formats_known"))

    def take_formats(self, saved, known):
        """The Linux types of a saved choice (this file, a settings backup) in this version's
        terms: a choice of every type gets types added since (T.saved_formats). formats_known
        records the types there are now, so a type left out on purpose stays out."""
        self["formats"] = T.saved_formats(saved, known) or list(T.LINUX_FORMATS)
        self["formats_known"] = list(T.LINUX_FORMATS)

    def save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = dict(self)
        if T.token_kept_apart():         # settings on a drive or NAS, token kept on this computer
            data.pop("token", None)      # (in github_token.txt only)
        T.write_safely(CONFIG_FILE, json.dumps(data, indent=2), private=True)   # holds the GitHub token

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
