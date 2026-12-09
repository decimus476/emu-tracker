# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The folder layout (emulators/, launchers/, tools/), and moving older layouts."""
import os
from pathlib import Path

from . import lists as _lists  # noqa: E402  (used while this module loads)


# --------------------------------------------------------------------------
# Folder layout. The folder you choose holds one folder per list:
#   <chosen folder>/emulators/        EMULATORS, plus this script's own files
#                                     (selection.json, emulators.txt, README.txt, the log...)
#   <chosen folder>/launchers/        LAUNCHERS
#   <chosen folder>/tools/        TOOLS
# Each of the three can have a folder of its own instead (the app's Settings, or
# --emulators-dir / --launchers-dir / --tools-dir); set_folders() works it all out.
# In the code, `root` is always the emulators folder, and folder_of() finds the other two.
# Older versions used the emulators folder itself as the chosen folder and kept the
# launchers inside it (_Launchers/); upgrade_layout() moves them out, once.
# --------------------------------------------------------------------------
EMULATORS_DIR = "emulators"
LAUNCHERS_DIR = "launchers"
TOOLS_DIR = "tools"
OLD_TOOLS_DIR = "rom-tools"                          # its name before 1.6.0
OLD_LAUNCHERS_DIRS = ("_Launchers", "Launchers")    # inside the emulators folder, in older versions
# The lists that sit beside the emulators. table: their definitions; dir: their folder;
# sel: their key in selection.json; the rest is how the text talks about them.
SIDE_LISTS = {
    "launcher": {"table": _lists.LAUNCHERS, "dir": LAUNCHERS_DIR, "sel": "launchers",
                 "title": "Launchers", "what": "launchers / frontends", "one": "launcher"},
    "tool":     {"table": _lists.TOOLS, "dir": TOOLS_DIR, "sel": "tools",
                 "title": "Tools", "what": "tools", "one": "tool"},
}
# The app's settings (gui.json) for a folder of their own, per kind ("" = the default)
FOLDER_SETTINGS = {"emulator": "emulators_folder", "launcher": "launchers_folder", "tool": "tools_folder"}
# This run's folders, from set_folders(): "master" = the main download folder (the
# defaults are inside it); "launcher" / "tool" = a folder of their own, if they have one.
FOLDERS = {}


def set_folders(chosen, own=None):
    """Work out the folders from the main download folder you chose and any folders of
    their own ({kind: path or ""}). Fills FOLDERS and returns the emulators folder (root)."""
    chosen, own = Path(chosen), own or {}
    FOLDERS.clear()
    # an emulators folder chosen as the main folder (versions before 1.3.0): the folder
    # above it is the main one (not when the emulators have a folder of their own - that
    # may be the main folder itself)
    FOLDERS["master"] = chosen.parent if is_emulators_folder(chosen) and not own.get("emulator") else chosen
    for kind in SIDE_LISTS:
        if own.get(kind):
            FOLDERS[kind] = Path(own[kind]).expanduser()
    return Path(own["emulator"]).expanduser() if own.get("emulator") else emulators_folder(chosen)


def folder_of(root, kind):
    """The folder that entries of this kind ("emulator", "launcher" or "tool") are saved in.
    root is the emulators folder. The others are in the main folder (beside the emulators,
    unless those have a folder of their own), or in a folder of their own (FOLDERS).
    Launchers that couldn't be moved out of an older layout yet are still found in their
    old place."""
    root = Path(root)
    if kind == "emulator":
        return root
    new = _side_folder(root, kind)
    if kind == "launcher" and not FOLDERS.get(kind) and not new.exists():
        for name in _exact_names(root, OLD_LAUNCHERS_DIRS):
            if (root / name).is_dir():
                return root / name
    if kind == "tool" and not FOLDERS.get(kind) and not new.exists():
        old = new.parent / OLD_TOOLS_DIR                # rom-tools/, until upgrade_layout renames it
        if _exact_names(new.parent, [OLD_TOOLS_DIR]) and old.is_dir():
            return old
    return new


def _exact_names(folder, names):
    """Which of `names` are in `folder`, spelt exactly so. Path.exists() isn't enough: on
    Windows, macOS and network shares (SMB) names ignore case, so asking for "Launchers"
    finds "launchers" too."""
    try:
        present = set(os.listdir(folder))
    except OSError:
        return []
    return [n for n in names if n in present]


def _side_folder(root, kind):
    """Where the launchers / tools go: their own folder, else <main folder>/<dir>."""
    if FOLDERS.get(kind):
        return Path(FOLDERS[kind])
    return Path(FOLDERS.get("master") or Path(root).parent) / SIDE_LISTS[kind]["dir"]


def all_folders(root, outermost=False):
    """The emulators, launchers and tools folders, those that exist. outermost:
    leave out a folder inside another one in the list (launchers still in their old place
    inside the emulators folder), for code that searches each folder and everything in it."""
    found = [f for f in dict.fromkeys([Path(root)] + [folder_of(root, k) for k in SIDE_LISTS])
             if f.is_dir()]
    if outermost:
        found = [f for f in found if not any(g != f and g in f.parents for g in found)]
    return found


def kind_of(key):
    """("emulator" | "launcher" | "tool", its definition) for a key, or (None, None)."""
    if key in _lists.EMULATORS:
        return "emulator", _lists.EMULATORS[key]
    for kind, side in SIDE_LISTS.items():
        if key in side["table"]:
            return kind, side["table"][key]
    return None, None


# --------------------------------------------------------------------------
# Folder layout: finding the emulators folder in the folder you chose, and moving the
# launchers out of it for setups made by versions before 1.3.0 (see "Folder layout" at
# the top for how the folders fit together).
# --------------------------------------------------------------------------
def is_emulators_folder(folder):
    """True if `folder` is itself an emulators folder: it holds this script's own files.
    Versions before 1.3.0 had you choose the emulators folder itself, so a folder chosen
    then (or chosen by mistake now) is recognised and used as it is. A folder that holds
    an emulators/ folder is a main folder, whatever else is in it. Names are matched
    exactly (_exact_names), so a main folder's launchers/ is never taken for Launchers/."""
    folder = Path(folder)
    if _exact_names(folder, [EMULATORS_DIR]):  # it holds an emulators folder: it's a main folder
        return False
    return bool(_exact_names(folder, [_selection.SELECTION_FILE, _health.STATUS_FILE, _reference.SYSTEMS_FILE, _reference.OLD_SYSTEMS_FILE,
                                      _logs.LOG_FILE, *OLD_LAUNCHERS_DIRS]))


def emulators_folder(chosen):
    """The emulators folder for the download folder you chose: <chosen>/emulators, unless
    `chosen` is already an emulators folder (see is_emulators_folder)."""
    chosen = Path(chosen)
    return chosen if is_emulators_folder(chosen) else chosen / EMULATORS_DIR


def upgrade_layout(root):
    """Versions before 1.3.0 kept the launchers inside the emulators folder (_Launchers/,
    and before that Launchers/). Move them beside it, to launchers/ - everything inside
    stays as it is, and the move is a rename, so it takes no time. Does nothing once
    done. If the move isn't possible, the launchers stay where they are and are still
    used there (folder_of() finds them). Also renames rom-tools/ to tools/ (1.6.0).
    Returns a message for the app, or "". Moves only inside the collection lock: if another
    copy of Emu Tracker is working on the collection, nothing moves (the next start tries
    again)."""
    root = Path(root)
    if not root.is_dir():
        return ""
    try:
        with _lock.COLLECTION_LOCK.hold(root):
            return _upgrade_layout(root)
    except _lock.FolderBusy:
        return ""


def _upgrade_layout(root):
    new = _side_folder(root, "launcher")
    try:
        names = os.listdir(root)       # exact names: on Windows / macOS, case doesn't count
    except OSError:
        return ""
    for name in OLD_LAUNCHERS_DIRS:
        old = root / name
        if name not in names or not old.is_dir():
            continue
        if new.exists():
            msg = (f"Both {old} and {new} exist. The launchers in {new} are used - move "
                   f"anything you want to keep from {old} into it, then delete {old}.")
        else:
            try:
                old.rename(new)
            except OSError as e:
                msg = (f"Couldn't move {old} to {new} ({e}), so the launchers stay where "
                       f"they are. Move the folder yourself to finish.")
            else:
                _logs.LOG.info(f"moved {old} -> {new}")
                msg = f"Moved the launchers out of the emulators folder: {old} -> {new}"
        print(f"({msg})")
        break
    else:
        msg = ""
    return "\n\n".join(m for m in (msg, _rename_tools_folder(root)) if m)


def _rename_tools_folder(root):
    """Versions before 1.6.0 called the tools folder rom-tools/. Rename it to tools/, once
    (a rename: nothing inside changes, and it takes no time). If it can't be renamed, the
    tools stay in rom-tools/ and are still used there (folder_of() finds them). Returns a
    message for the app, or ""."""
    if FOLDERS.get("tool"):                             # the tools have a folder of their own
        return ""
    new = _side_folder(root, "tool")
    old = new.parent / OLD_TOOLS_DIR
    if not _exact_names(new.parent, [OLD_TOOLS_DIR]) or not old.is_dir():
        return ""
    if _exact_names(new.parent, [TOOLS_DIR]):
        msg = (f"Both {old} and {new} exist. The tools in {new} are used - move anything you "
               f"want to keep from {old} into it, then delete {old}.")
    else:
        try:
            old.rename(new)
        except OSError as e:
            msg = (f"Couldn't rename {old} to {new} ({e}), so the tools stay where they are. "
                   f"Rename the folder yourself to finish.")
        else:
            _logs.LOG.info(f"moved {old} -> {new}")
            msg = f"Renamed the tools folder: {old} -> {new}"
    print(f"({msg})")
    return msg


def write_reference_files(root, selected, sel):
    """Write emulators.txt and README.txt in the root folder (README only when it changed),
    and remove the Commands.txt that older versions wrote.
    """
    root.mkdir(parents=True, exist_ok=True)
    _reference.write_systems_file(root, selected, sel)
    p, text = root / _reference.README_FILE, _reference.readme_text()
    if not p.exists() or p.read_text(encoding="utf-8") != text:
        _common.write_safely(p, text)
    old = root / _reference.OLD_COMMANDS_FILE           # replaced by README.txt: remove the script's old copy
    if old.exists() and old.read_text(encoding="utf-8", errors="replace").startswith("emu_tracker.py - command"):
        old.unlink()


from . import common as _common, health as _health, lock as _lock, logs as _logs, reference as _reference, selection as _selection  # noqa: E402,F401  (used inside functions; imported last)
