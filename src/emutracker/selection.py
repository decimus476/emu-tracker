# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Your selection (selection.json) and the picker's questions."""
import json
import re
import shutil
from datetime import datetime


# --------------------------------------------------------------------------
# Your selection (which emulators / OSes / Linux formats to keep updated)
#   Saved in <root>/selection.json. Change it with --select.
# --------------------------------------------------------------------------
SELECTION_FILE = "selection.json"
OS_HELP = {"Windows": "", "Linux": "", "macOS": "", "Android": "(.apk)", "iOS": "(.ipa, sideload)"}
FORMAT_HELP = {"appimage": "AppImage - single portable file, runs on most distros",
               "deb": ".deb package - Debian, Ubuntu, Mint...",
               "rpm": ".rpm package - Fedora, openSUSE...",
               "arch": "Arch package (.pkg.tar.zst) - Arch, CachyOS, EndeavourOS, Manjaro...",
               "flatpak": "Flathub installer (.flatpakref) - flatpak install --from <file>",
               "archive": "tar / zip archives and plain programs (portable builds)"}


def load_selection(root):
    """Your saved choices from selection.json, cleaned up: unknown emulators and options
    dropped, defaults filled in, and "_missing" listing settings this file doesn't
    have yet (added in a newer version of the script, so they get asked).
    """
    p = root / SELECTION_FILE
    if not p.exists():
        return None
    try:
        sel = json.loads(p.read_text())
    except json.JSONDecodeError:
        print(f"  !! {p} is damaged; run with --select to choose again.")
        return None
    keep = sel.get("keep_archived", 0)
    return {"emulators": [k for k in sel.get("emulators", []) if k in _lists.EMULATORS],
            "oses": [o for o in sel.get("oses", []) if o in _common.ALL_OSES] or list(_common.ALL_OSES),
            # in this version's types: a choice of every type gets types added since it was saved
            "linux_formats": _classify.saved_formats(sel.get("linux_formats"), sel.get("linux_formats_known"))
                             or list(_classify.LINUX_FORMATS),
            "cpu": [c for c in sel.get("cpu", []) if c in _classify.CPU_TYPES] or list(_classify.CPU_TYPES),
            "keep_archived": keep if isinstance(keep, int) and keep > 0 else 0,
            "unpack": bool(sel.get("unpack", False)),
            "extras": [e for e in sel.get("extras", []) if e in _classify.EXTRA_TYPES],
            # older selections: the cores bundle came with the "libretro" extra
            "retroarch_cores": bool(sel.get("retroarch_cores", "libretro" in sel.get("extras", []))),
            "layout": sel.get("layout") if sel.get("layout") in _classify.LAYOUTS else "by_os",
            "ask_github_token": sel.get("ask_github_token", True) is not False,
            # launchers and tools: {key: "stable" | "prerelease" | "both"}
            **{side["sel"]: {k: v for k, v in (sel.get(side["sel"]) or {}).items()
                             if k in side["table"] and v in _lists.SIDE_VERSIONS}
               for side in _folders.SIDE_LISTS.values()},
            # settings added in later versions of this script that this file doesn't have yet
            "_missing": [k for k in NEW_SETTINGS if k not in sel]}


NEW_SETTINGS = ["layout", "cpu", "keep_archived", "unpack", "extras", "retroarch_cores", "launchers",
                "tools"]


def save_selection(root, sel):
    """Write selection.json (keys starting with _ are not saved)."""
    root.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in sel.items() if not k.startswith("_")}
    clean["linux_formats_known"] = list(_classify.LINUX_FORMATS)   # the types there were (saved_formats)
    _common.write_safely(root / SELECTION_FILE, json.dumps(clean, indent=2))


def _ask(prompt):
    """input() that returns "" instead of failing when there is no keyboard."""
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _split_tokens(text):
    """Commas separate entries when present (so 'game boy, saturn' works);
    otherwise spaces do."""
    parts = text.split(",") if "," in text else text.split()
    return [p.strip().lower() for p in parts if p.strip()]


def _numbers(tok, count):
    """'4' or '7-10' -> list of 0-based indexes, or None."""
    m = re.fullmatch(r"(\d+)\s*(?:-\s*(\d+))?", tok)
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2) or m.group(1))
    if not 1 <= a <= b <= count:
        return None
    return list(range(a - 1, b))


def _confirm(prompt):
    """Ask a yes/no question where Enter means yes."""
    return _ask(prompt).lower() in ("", "y", "yes")


def pick_emulators(current):
    """The emulator question: list every emulator with its systems, then read numbers,
    ranges, names, systems or 'all', and confirm.
    """
    keys = sorted(_lists.EMULATORS, key=lambda k: _lists.EMULATORS[k]["name"].lower())
    print("\nWhich emulators do you want to download and keep updated?\n")
    for i, k in enumerate(keys, 1):
        cfg = _lists.EMULATORS[k]
        mark = "*" if current and k in current else " "
        systems = ", ".join(cfg.get("systems") or [])
        line = f"  {mark}{i:>3}. {cfg['name']:<18} {systems}"
        print(line if len(line) <= 110 else line[:107] + "...")
    print("\n  Type numbers and ranges (1 4 7-10), emulator names (pcsx2 dolphin),")
    print("  systems (saturn, snes, game boy - use commas for names with spaces), or 'all'.")
    if current:
        print("  * = currently selected. Press Enter to keep the current selection.")
    while True:
        text = _ask("  Emulators: ")
        if not text:
            if current:
                return list(current)
            print("  Pick at least one.")
            continue
        chosen, bad = [], []
        for tok in _split_tokens(text):
            if tok == "all":
                chosen += keys
                continue
            idx = _numbers(tok, len(keys))
            if idx is not None:
                chosen += [keys[i] for i in idx]
                continue
            hit = [k for k in keys if tok in (k, _lists.EMULATORS[k]["name"].lower())]
            if not hit:          # not an emulator name: search the systems instead
                hit = [k for k in keys if any(tok in s.lower() for s in _lists.EMULATORS[k].get("systems", []))]
            if hit:
                chosen += hit
            else:
                bad.append(tok)
        if bad:
            print(f"  Didn't recognise: {', '.join(bad)}. Try again.")
            continue
        chosen = list(dict.fromkeys(chosen))
        if _confirm(f"  Download these {len(chosen)} emulator(s)? [Y/n]: "):
            return chosen


def pick_options(title, options, helps, current, allow_none=False):
    """A multiple-choice question (OSes, Linux formats, CPU types, extras): list the
    options, read numbers or names, 'all' (or 'none' when allowed).
    """
    print(f"\n{title}\n")
    for i, o in enumerate(options, 1):
        mark = "*" if o in current else " "
        print(f"  {mark}{i:>2}. {o:<10} {helps.get(o, '')}")
    print("\n  Type numbers or names, or 'all'" + (" or 'none'" if allow_none else "")
          + ". Enter keeps the * entries.")
    while True:
        text = _ask("  Choice: ")
        if not text:
            return [o for o in options if o in current]
        if allow_none and text.lower() == "none":
            return []
        chosen, bad = set(), []
        for tok in _split_tokens(text):
            idx = _numbers(tok, len(options))
            if tok == "all":
                chosen |= set(options)
            elif idx is not None:
                chosen |= {options[i] for i in idx}
            elif any(tok == o.lower() for o in options):
                chosen |= {o for o in options if o.lower() == tok}
            else:
                bad.append(tok)
        if bad:
            print(f"  Didn't recognise: {', '.join(bad)}. Try again.")
        elif not chosen:
            print("  Pick at least one.")
        else:
            return [o for o in options if o in chosen]


def handle_deselected(root, selected, table=None, what="emulators"):
    """Offer to keep / archive / delete folders of emulators (or launchers / tools) that
    are not selected. root: the folder they are in. Archived folders go to <root>/_archive/."""
    table = _lists.EMULATORS if table is None else table
    gone = [table[k]["name"] for k in table
            if k not in selected and (root / table[k]["name"]).is_dir()]
    if not gone:
        return
    print(f"\nYou have downloads for {what} you didn't select: {', '.join(gone)}")
    print(f"  [k] Keep them (just stop updating)   [a] Archive (move to {root.name}/_archive/)")
    print("  [d] Delete them                      [e] Ask for each one")
    while (choice := (_ask("  Choice [k]: ").lower() or "k")) not in ("k", "a", "d", "e"):
        print("  Please enter k, a, d or e.")
    for name in gone:
        act = choice
        if choice == "e":
            while (act := (_ask(f"  {name}: [k]eep / [a]rchive / [d]elete [k]: ").lower() or "k")) \
                    not in ("k", "a", "d"):
                pass
        folder = root / name
        if act == "a":
            dest_dir = root / "_archive"
            dest_dir.mkdir(exist_ok=True)
            dest = dest_dir / f"{name}_{datetime.now():%Y-%m-%d}"
            n = 2
            while dest.exists():
                dest = dest_dir / f"{name}_{datetime.now():%Y-%m-%d}_{n}"
                n += 1
            shutil.move(str(folder), str(dest))
            print(f"  Archived {name} -> {dest.relative_to(root)}")
        elif act == "d":
            if _ask(f"  Permanently delete {folder}? Type 'yes' to confirm: ").lower() == "yes":
                shutil.rmtree(folder)
                print(f"  Deleted {name}")
            else:
                print(f"  Kept {name}")


def pick_side(kind, current, oses):
    """{key: "stable" | "prerelease" | "both"} for the launchers (kind "launcher") or ROM
    tools (kind "tool") to keep updated."""
    side = _folders.SIDE_LISTS[kind]
    table, one = side["table"], side["one"]
    keys = sorted(table, key=lambda k: table[k]["name"].lower())
    print(f"\nWhich {side['what']} do you want? (saved in {side['dir']}/)\n")
    for i, k in enumerate(keys, 1):
        cfg = table[k]
        mark = "*" if k in current else " "
        extra = "  (manual download)" if cfg.get("manual") else ""
        print(f"  {mark}{i:>2}. {cfg['name']:<16} {cfg['platforms']:<22} {cfg['about']}{extra}")
    print("\n  Type numbers or names, 'all' or 'none'." + (" Enter keeps the * entries." if current
                                                          else " Enter = none."))
    while True:
        text = _ask(f"  {side['title']}: ")
        if not text:
            chosen = [k for k in keys if k in current]
            break
        if text.lower() == "none":
            chosen = []
            break
        chosen, bad = [], []
        for tok in _split_tokens(text):
            idx = _numbers(tok, len(keys))
            if tok == "all":
                chosen += keys
            elif idx is not None:
                chosen += [keys[i] for i in idx]
            elif (hit := [k for k in keys if tok in (k, table[k]["name"].lower())]):
                chosen += hit
            else:
                bad.append(tok)
        if bad:
            print(f"  Didn't recognise: {', '.join(bad)}. Try again.")
            continue
        chosen = [k for k in keys if k in chosen]
        if _confirm(f"  Download these {len(chosen)} {one}(s)? [Y/n]: "):
            break
    if not chosen:
        return {}

    for k in chosen:
        plat = [o.strip() for o in table[k]["platforms"].split(",") if o.strip()]
        if plat and not set(plat) & set(oses):          # (custom ones may not say)
            print(f"  Note: {table[k]['name']} is for {table[k]['platforms']}, which isn't "
                  f"one of your OSes ({', '.join(oses)}) - nothing will be downloaded for it.")
        if table[k].get("manual"):
            print(f"  Note: {table[k]['name']}: {table[k]['manual']}")

    vkeys = list(_lists.SIDE_VERSIONS)
    print(f"\nWhich versions of the {side['what']}?\n")
    for i, v in enumerate(vkeys, 1):
        print(f"   {i}. {v:<11} {_lists.SIDE_VERSIONS[v]}")

    def ask_version(prompt, default):
        """Read 1-3 or a version name (stable / prerelease / both)."""
        while True:
            t = _ask(f"{prompt} [{default}]: ").lower()
            if not t:
                return default
            if t in ("1", "2", "3"):
                return vkeys[int(t) - 1]
            hit = [v for v in vkeys if v.startswith(t) or (t in ("pre", "pre-release", "beta") and v == "prerelease")]
            if len(hit) == 1:
                return hit[0]
            print("  Please enter 1, 2 or 3.")

    prev = [current[k] for k in chosen if k in current]
    common = max(set(prev), key=prev.count) if prev else "stable"
    default = ask_version("  For all of them", common)
    result = {k: default for k in chosen}
    if len(chosen) > 1 and _ask(f"  Choose separately for some {one}s? [y/N]: ").lower() in ("y", "yes"):
        for k in chosen:
            result[k] = ask_version(f"    {table[k]['name']}", current.get(k, default))
    for k in chosen:                     # sites that list only stable releases (RomVault...)
        if table[k].get("source") not in _sources.NIGHTLY_SOURCES:
            result[k] = "stable"
    return result


def pick_retroarch_cores(current):
    """The RetroArch cores bundle question (asked only when RetroArch is selected)."""
    print("\nRetroArch: also download its cores bundle?")
    print("  RetroArch plays nothing without cores. It can fetch them later with its online")
    print("  updater, but the bundle saves every core for that exact RetroArch version - useful")
    print("  for an archive or offline use. It is large: one .7z per platform you download.")
    print("  Saved in RetroArch/<OS>/extras/RetroArch cores/ and never unpacked.")
    while True:
        text = _ask(f"  Download the cores bundle? {'[Y/n]' if current else '[y/N]'}: ").lower()
        if not text:
            return current
        if text in ("y", "yes", "n", "no"):
            return text.startswith("y")
        print("  Please answer y or n.")


def pick_cpu(current):
    """The CPU types question."""
    print("\n  (If an emulator has no build for these, the closest one available is downloaded.)")
    return pick_options("Which CPU types do you want builds for? (Windows / Linux / macOS)",
                        _classify.CPU_TYPES, _classify.CPU_HELP, current)


def pick_keep(current):
    """The question: how many archived versions to keep (0 = all)."""
    print("\nHow many old versions should each _archive folder keep?")
    print("  Older archived versions are deleted automatically. 'all' keeps everything.")
    shown = str(current) if current else "all"
    while True:
        text = _ask(f"  Keep [{shown}]: ").lower()
        if not text:
            return current
        if text in ("all", "0"):
            return 0
        if text.isdigit():
            return int(text)
        print("  Enter a number such as 3, or 'all'.")


def pick_unpack(current):
    """The question: unpack downloaded archives or not."""
    print("\nUnpack downloaded .zip / .7z / .tar files into a ready-to-run folder next to them?")
    print("  - .7z files need 7-Zip installed (or: pip install py7zr).")
    print("  - When a version is replaced, its unpacked folder is archived or deleted with it,")
    print("    so keep saves and settings outside it, or back them up.")
    while True:
        text = _ask(f"  Unpack? {'[Y/n]' if current else '[y/N]'}: ").lower()
        if not text:
            return current
        if text in ("y", "yes", "n", "no"):
            return text.startswith("y")
        print("  Please answer y or n.")


def pick_layout(current):
    """The question: OS folders, or all files together in each emulator's folder."""
    print("\nHow should downloads be organised inside each emulator's folder?\n")
    keys = list(_classify.LAYOUTS)
    for i, k in enumerate(keys, 1):
        print(f"  {'*' if k == current else ' '}{i}. {_classify.LAYOUTS[k]}")
    print("\n  Files you already have are moved to match. Enter keeps the * choice.")
    while True:
        text = _ask("  Choice: ").lower()
        if not text:
            return current
        if text in ("1", "2"):
            return keys[int(text) - 1]
        if text in ("os", "by os", "folders"):
            return "by_os"
        if text in ("flat", "together", "root"):
            return "flat"
        print("  Please enter 1 or 2.")


def ask_settings(sel, which):
    """Ask the extra-setting questions named in `which` and store the answers in sel."""
    if "layout" in which:
        sel["layout"] = pick_layout(sel["layout"])
    if "cpu" in which and {"Windows", "Linux", "macOS"} & set(sel["oses"]):
        sel["cpu"] = pick_cpu(sel["cpu"])
    if "keep_archived" in which:
        sel["keep_archived"] = pick_keep(sel["keep_archived"])
    if "unpack" in which:
        sel["unpack"] = pick_unpack(sel["unpack"])
    if "extras" in which:
        print("\n  (Saved in <Emulator>/<OS>/extras/<type>/, never unpacked. Files with no OS"
              " go in <Emulator>/Other/.)")
        sel["extras"] = pick_options("Which extra files do you want to keep as well?",
                                     _classify.EXTRA_TYPES, _classify.EXTRA_HELP, sel["extras"], allow_none=True)
    if "retroarch_cores" in which and "retroarch" in sel["emulators"]:
        sel["retroarch_cores"] = pick_retroarch_cores(sel.get("retroarch_cores", False))
    for kind, side in _folders.SIDE_LISTS.items():                # launchers, then tools
        if side["sel"] in which:
            sel[side["sel"]] = pick_side(kind, sel.get(side["sel"]) or {}, sel["oses"])


def run_picker(root, current):
    """The full set of questions (first run, or --select). Saves selection.json and then
    offers to keep / archive / delete emulators, launchers and tools you deselected.
    """
    cur = current or {"emulators": [], "oses": list(_common.ALL_OSES), "linux_formats": list(_classify.LINUX_FORMATS),
                      "cpu": list(_classify.CPU_TYPES), "keep_archived": 0, "unpack": False, "extras": [],
                      "layout": "by_os", "launchers": {}, "tools": {}, "retroarch_cores": False}
    emus = pick_emulators(cur["emulators"])
    oses = pick_options("Which operating systems do you want downloads for?",
                        _common.ALL_OSES, OS_HELP, cur["oses"])
    formats = cur["linux_formats"]
    if "Linux" in oses:
        formats = pick_options("Which Linux package types do you want?",
                               _classify.LINUX_FORMATS, FORMAT_HELP, cur["linux_formats"])
    sel = {"emulators": emus, "oses": oses, "linux_formats": formats, "cpu": cur["cpu"],
           "keep_archived": cur["keep_archived"], "unpack": cur["unpack"], "extras": cur["extras"],
           "layout": cur["layout"], "launchers": cur["launchers"], "tools": cur.get("tools") or {},
           "retroarch_cores": cur["retroarch_cores"],
           "ask_github_token": cur.get("ask_github_token", True)}
    ask_settings(sel, NEW_SETTINGS)
    save_selection(root, sel)
    print(f"\nSaved to {root / SELECTION_FILE}. Run with --select to change it.")
    handle_deselected(root, emus)
    for kind, side in _folders.SIDE_LISTS.items():
        handle_deselected(_folders.folder_of(root, kind), sel[side["sel"]], side["table"], side["what"])
    return sel


def ask_missing_settings(root, sel):
    """A selection saved by an older version of this script: ask only the new questions."""
    print("\nThis version of Emu Tracker has new settings. Your other choices are kept.")
    ask_settings(sel, sel["_missing"])
    sel["_missing"] = []
    save_selection(root, sel)
    print(f"Saved to {root / SELECTION_FILE}.")


from . import classify as _classify, common as _common, folders as _folders, lists as _lists, sources as _sources  # noqa: E402,F401  (used inside functions; imported last)
