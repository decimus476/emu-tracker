# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Your own entries: custom_emulators.json, custom_launchers.json, custom_tools.json."""
import json
import re
from pathlib import Path


# --------------------------------------------------------------------------
# Custom emulators, launchers and tools - added from the app (+ Custom) or the CLI
# (--add-github / --add-link), one file per kind in the emulators folder:
#   custom_emulators.json   custom_launchers.json   custom_tools.json
#   {"<key>": {"name": "...", "source": "github", "repo": "owner/repo", "systems": [...]},
#    "<key>": {"name": "...", "source": "static", "urls": [{"url": "...", "os": "Windows"}],
#              "version": "1.0"}}
# Launchers and tools have "about" (one line) instead of "systems". Keys start with
# "custom_", which the online list may not use, so the two never clash.
# --------------------------------------------------------------------------
CUSTOM_FILES = {"emulator": "custom_emulators.json", "launcher": "custom_launchers.json",
                "tool": "custom_tools.json"}
CUSTOM_WHAT = {"emulator": "emulator", "launcher": "launcher", "tool": "tool"}   # in messages


# Names Windows keeps for devices: a folder can't be called this, with or without an extension.
_WINDOWS_DEVICES = {"con", "prn", "aux", "nul", *(f"{d}{n}" for d in ("com", "lpt") for n in range(1, 10))}


def name_problem(name):
    """Why `name` can't be a custom entry's name - each one gets a folder named after it,
    which must work on Windows, macOS and Linux - or "" if it's fine."""
    if not name.strip():
        return "give it a name"
    bad = sorted(set(re.findall(r'[<>:"/\\|?*]', name)))
    if bad:
        return f"a name can't contain {' '.join(bad)} (it is used as a folder name)"
    if any(ord(c) < 32 for c in name):
        return "a name can't contain tabs or other control characters"
    if name.startswith("_"):
        return "a name can't start with _ (Emu Tracker's own folders, like _archive, do)"
    if name.endswith((".", " ")) or name.startswith(" "):
        return "a name can't start with a space or end with a space or a dot (Windows doesn't allow it)"
    if name.split(".")[0].strip().lower() in _WINDOWS_DEVICES:
        return f"{name} is a name Windows keeps for itself - pick another"
    return ""


def table_for(kind):
    """The definitions table of a kind: EMULATORS, LAUNCHERS or TOOLS."""
    return _lists.EMULATORS if kind == "emulator" else _folders.SIDE_LISTS[kind]["table"]


def load_custom(root, kind):
    """Merge one kind's custom file (custom_emulators.json...) into its table. Entries that
    can't be used are skipped. Returns the custom entries {key: cfg}."""
    try:
        data = json.loads((Path(root) / CUSTOM_FILES[kind]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = {}
    for key, cfg in (data or {}).items():
        if not isinstance(cfg, dict) or not isinstance(cfg.get("name"), str) or name_problem(cfg["name"]) \
                or cfg.get("source") not in ("github", "static"):
            continue
        if cfg["source"] == "github" and not re.fullmatch(r"[\w.-]+/[\w.-]+", cfg.get("repo", "")):
            continue
        if cfg["source"] == "static" and not cfg.get("urls"):
            continue
        cfg = dict(cfg, custom=True)
        if kind == "emulator":
            cfg["systems"] = list(cfg.get("systems") or [])
        else:                           # what the launcher / tool lists expect to find
            cfg.setdefault("about", "")
            cfg.setdefault("platforms", "")
            cfg.update(kind=kind, nightly_dir="pre-release", nightly_label="pre-release")
        good[key] = cfg
        table_for(kind)[key] = cfg
    return good


def load_custom_emulators(root):
    """Load the custom emulators, launchers and tools into their tables.
    Returns {kind: {key: cfg}}."""
    return {kind: load_custom(root, kind) for kind in CUSTOM_FILES}


def add_custom_emulator(root, cfg, kind="emulator"):
    """Add a custom emulator / launcher / tool ({"name", "source": "github", "repo"} or
    {"name", "source": "static", "urls"}) to its custom file. Returns its key; ValueError if
    the name is already used or can't be a folder name (each one gets a folder named after it)."""
    problem = name_problem(cfg["name"])
    if problem:
        raise ValueError(problem)
    clash = [c["name"].lower() for t in (_lists.EMULATORS, _lists.LAUNCHERS, _lists.TOOLS) for c in t.values()]
    if cfg["name"].lower() in clash:
        raise ValueError(f"there is already an entry called {cfg['name']} - pick another name")
    custom = load_custom(root, kind)
    base = "custom_" + (re.sub(r"\W+", "_", cfg["name"].lower()).strip("_") or "entry")
    key, n = base, 2
    while _folders.kind_of(key)[0]:              # keys are shared by every kind (--only)
        key, n = f"{base}_{n}", n + 1
    custom[key] = dict(cfg, systems=list(cfg.get("systems") or [])) if kind == "emulator" else dict(cfg)
    save_custom(root, kind, custom)
    load_custom(root, kind)
    return key


def github_repo(text):
    """owner/repo from "owner/repo" or a GitHub link, or None."""
    text = text.strip().removesuffix(".git").rstrip("/")
    m = re.search(r"github\.com/([\w.-]+/[\w.-]+)", text) or re.fullmatch(r"([\w.-]+/[\w.-]+)", text)
    return m.group(1) if m else None


# What load_custom adds to a launcher / tool: not saved
_CUSTOM_ADDED = {"custom", "kind", "nightly_dir", "nightly_label"}


def save_custom(root, kind, custom):
    """Write one kind's custom file (what load_custom added is not saved)."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    clean = {k: {kk: vv for kk, vv in v.items() if kk not in _CUSTOM_ADDED} for k, v in custom.items()}
    _common.write_safely(root / CUSTOM_FILES[kind], json.dumps(clean, indent=2))


from . import common as _common, folders as _folders, lists as _lists  # noqa: E402,F401  (used inside functions; imported last)
