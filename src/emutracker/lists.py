# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The emulator list (definitions/emulators.json): loading, checking, the online copy."""
import json
import re
import sys
import time
from pathlib import Path


# --------------------------------------------------------------------------
# The emulator list: definitions/emulators.json, the one place entries are written. Edit it,
# then run scripts/format_list.py (the tests check the layout). It's loaded here into
# EMULATORS, LAUNCHERS and TOOLS; the app also downloads it daily from the GitHub repository
# (APP_REPO), so fixes reach everyone without a release (see use_definitions).
#
#   "systems"   short code -> system name ("nes": "Nintendo NES / Famicom"). Entries list
#               codes; they become the names here (shown in the app and emulators.txt).
#   Every entry:
#     name        shown everywhere
#     source      github | forgejo | gitlab | sourceforge | static | page | page_versions |
#                 nightly_link | dolphin | pj64 | mednafen | redream | yabause | retroarch
#     repo / repos, host, project... where the source finds releases (see each fetcher)
#     icon        a logo link ("" = no logo: the letter tile); else Flathub / Forgejo / favicon
#     why         notes for whoever maintains the list (not shown in the app)
#     Optional:   nightly_repo, fallback_repo, tag (pin a rolling release tag), tags / tag_os,
#                 tag_re (GitHub: only releases whose tag matches this regex count),
#                 exclude (regex of file names to skip), extra_re ([category, regex] pairs),
#                 default_os (OS to assume when a file name gives no hint), flathub (app id),
#                 note (shown in emulators.txt), retired (reason: no download source any more;
#                 kept in the list, files kept, not checked), manual (no direct download: the
#                 run explains where to get it), os_rules, urls / version (static links)
#   Emulators:    systems (codes)
#   Launchers and tools: platforms (what it runs on), about (one line on what it does). They
#                 are saved in <chosen folder>/launchers/ and tools/; their "pre-release" is the
#                 newest release of any kind, kept in pre-release/ folders.
# --------------------------------------------------------------------------
DEFINITIONS_SCHEMA = 2
DEFINITIONS_FILE = Path("definitions") / "emulators.json"
SIDE_DEFAULTS = {"nightly_dir": "pre-release", "nightly_label": "pre-release"}


def builtin_definitions_path():
    """definitions/emulators.json as shipped: in a PyInstaller bundle, else in the project (or
    installed share) folder two levels above this file (src/emutracker/tracker.py)."""
    bases = ([Path(sys._MEIPASS)] if getattr(sys, "_MEIPASS", None) else []) + \
        [Path(__file__).resolve().parent.parent.parent]
    for base in bases:
        if (base / DEFINITIONS_FILE).is_file():
            return base / DEFINITIONS_FILE
    raise RuntimeError(f"{DEFINITIONS_FILE} is missing (looked in {', '.join(map(str, bases))})")


def system_names(codes, systems):
    """Entry system codes -> names, with the list's "systems" table. Raises ValueError on an
    unknown code. A name (from lists before 1.7.0) is kept as it is."""
    names = []
    for code in codes:
        if code in systems:
            names.append(systems[code])
        elif code in systems.values():
            names.append(code)
        else:
            raise ValueError(f"unknown system code {code!r}")
    return names


def definitions_tables(data):
    """{section: {key: definition}} from an emulator list: system codes turned into names, and
    launchers / tools marked with their kind. Raises ValueError if a code is unknown."""
    systems = data.get("systems") or {}
    out = {}
    for section, kind in (("emulators", "emulator"), ("launchers", "launcher"), ("tools", "tool")):
        table = {}
        for key, cfg in (data.get(section) or {}).items():
            cfg = dict(cfg)
            if isinstance(cfg.get("systems"), list):
                try:
                    cfg["systems"] = system_names(cfg["systems"], systems)
                except ValueError as e:
                    raise ValueError(f"{section}/{key}: {e}") from None
            if kind != "emulator":
                cfg.update(kind=kind, **SIDE_DEFAULTS)
            table[key] = cfg
        out[section] = table
    return out


def load_builtin_definitions():
    data = json.loads(builtin_definitions_path().read_text(encoding="utf-8"))
    tables = definitions_tables(data)
    return tables["emulators"], tables["launchers"], tables["tools"]


EMULATORS, LAUNCHERS, TOOLS = load_builtin_definitions()

# Which releases to follow, for each launcher / tool (saved in selection.json)
SIDE_VERSIONS = {"stable": "stable releases only",
                 "prerelease": "newest release, betas / pre-releases included",
                 "both": "both (pre-releases go in a pre-release/ folder)"}


# --------------------------------------------------------------------------
# Checking an emulator list (definitions/emulators.json; the format is described where it's
# loaded, near the top). A downloaded list is plain JSON - checked here key by key, never run
# as code - and it can only add or change entries, not remove them.
# --------------------------------------------------------------------------
DEFINITION_KEYS = {"name", "source", "systems", "repo", "repos", "nightly_repo", "fallback_repo",
                   "tag", "tags", "tag_os", "tag_re", "exclude", "default_os", "flathub", "note", "retired",
                   "manual", "host", "project", "sf_path", "sf_version_re", "page", "link_re",
                   "os_rules", "urls", "version", "workflows", "extra_re", "about", "platforms",
                   "homepage", "icon", "why"}
_REGEX_KEYS = ("exclude", "link_re", "sf_version_re", "tag_re")
_URL_KEYS = ("host", "page", "homepage")


def _plain(v, depth=0):
    """True for JSON-plain values (strings, numbers, booleans, lists / objects of them)."""
    if depth > 4:
        return False
    if v is None or isinstance(v, (str, bool, int, float)):
        return True
    if isinstance(v, (list, tuple)):
        return all(_plain(x, depth + 1) for x in v)
    if isinstance(v, dict):
        return all(isinstance(k, str) and _plain(x, depth + 1) for k, x in v.items())
    return False


def validate_definition(cfg):
    """None if `cfg` is a usable emulator / launcher definition, else what's wrong with it."""
    if not isinstance(cfg, dict):
        return "not an object"
    unknown = set(cfg) - DEFINITION_KEYS
    if unknown:
        return "unknown keys: " + ", ".join(sorted(unknown))
    if not isinstance(cfg.get("name"), str) or not cfg["name"].strip():
        return "no name"
    if (problem := _custom.name_problem(cfg["name"])):      # it becomes a folder name
        return f"bad name: {problem}"
    if cfg.get("source") not in _sources.FETCHERS:
        return f"unknown source {cfg.get('source')!r}"
    if not all(_plain(v) for v in cfg.values()):
        return "values must be plain text / numbers / lists"
    urls = [cfg[k] for k in _URL_KEYS if k in cfg]
    if cfg.get("icon"):                      # "" = no logo
        urls.append(cfg["icon"])
    for u in cfg.get("urls") or []:
        urls.append(u.get("url") if isinstance(u, dict) else u)
    if any(not isinstance(u, str) or not u.startswith("https://") for u in urls):
        return "every link must start with https://"
    try:
        for k in _REGEX_KEYS:
            if k in cfg:
                re.compile(cfg[k])
        for rule in cfg.get("os_rules") or []:
            if isinstance(rule, list) and rule and isinstance(rule[0], str):
                re.compile(rule[0])
        for _cat, rx in cfg.get("extra_re") or []:
            re.compile(rx)
    except (re.error, TypeError, ValueError) as e:
        return f"bad pattern: {e}"
    return None


ONLINE_EVERY = 86400       # the CLI checks the online emulator list / app version once a day


def definitions_usable(data):
    """True if a downloaded (or cached) emulator list is for this version of Emu Tracker:
    not too new (min_app_version) and not older than this version ("app_version", the version
    it was exported from). An older list would undo this version's own changes - e.g. a list
    from 1.5.0 has none of 1.6.0's logo links - so this version's built-in list is used instead.
    Lists from before 1.6.1 have no "app_version" and are always older."""
    if not isinstance(data, dict):
        return False
    mine = _thispc.version_tuple(_thispc.app_version())
    return (_thispc.version_tuple(data.get("min_app_version", "0")) <= mine
            and _thispc.version_tuple(str(data.get("app_version", "0"))) >= mine)


def use_definitions(data):
    """Apply a downloaded emulator list if this version can use it. Returns (added, changed)."""
    if not definitions_usable(data):
        return [], []
    try:
        added, changed, problems = apply_definitions(data)
    except ValueError as e:
        print(f"(emulator list ignored: {e})")
        return [], []
    for p in problems:
        print(f"(emulator list: skipped {p})")
    return added, changed


def load_cached_definitions():
    """The emulator list last downloaded (by the app or the CLI), from the app's cache."""
    try:
        use_definitions(json.loads((_appdata.app_dirs()[1] / "definitions.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass


def check_online(force=False):
    """Once a day (like the app): fetch the online emulator list - fixes for moved download
    pages reach you without a new version - and say if a newer Emu Tracker is out."""
    repo, cache = _thispc.app_repo(), _appdata.app_dirs()[1]
    stamp = cache / "cli_online_check"
    try:
        if not repo or (not force and time.time() - stamp.stat().st_mtime < ONLINE_EVERY):
            return
    except OSError:
        pass                                  # never checked
    try:
        text = _net.get_text(f"https://raw.githubusercontent.com/{repo}/main/definitions/emulators.json")
        data = json.loads(text)
        added, changed = use_definitions(data)
        cache.mkdir(parents=True, exist_ok=True)
        _common.write_safely(cache / "definitions.json", json.dumps(data))
        if added or changed:
            print(f"Emulator list updated online: {len(added)} new, {len(changed)} changed.")
    except Exception as e:
        print(f"(couldn't check the online emulator list: {e})")
    try:
        tag = str(_net.get_json(f"https://api.github.com/repos/{repo}/releases/latest").get("tag_name", ""))
        if tag and _thispc.version_tuple(tag) > _thispc.version_tuple(_thispc.app_version()):
            print(f"Emu Tracker {tag.lstrip('v')} is available (you have {_thispc.app_version()}): "
                  f"https://github.com/{repo}/releases/latest")
    except Exception:
        pass
    try:
        cache.mkdir(parents=True, exist_ok=True)
        stamp.touch()
    except OSError:
        pass


def apply_definitions(data):
    """Merge downloaded definitions into EMULATORS / LAUNCHERS / TOOLS (custom entries are
    never touched). Existing entries are updated in place. Returns (added, changed, problems).
    System codes become names with the list's own "systems" table, so a downloaded list can
    bring new systems with it."""
    if not isinstance(data, dict) or data.get("schema") != DEFINITIONS_SCHEMA:
        raise ValueError("not an emulator list this version understands")
    added, changed, problems = [], [], []
    sections = [("emulators", EMULATORS, "emulator")] + \
        [(side["sel"], side["table"], kind) for kind, side in _folders.SIDE_LISTS.items()]
    systems = data.get("systems") or {}
    for section, table, kind in sections:
        for key, cfg in (data.get(section) or {}).items():
            if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", key) or key.startswith("custom_"):
                problems.append(f"{section}/{key}: bad key")
                continue
            err = validate_definition(cfg)
            if not err and isinstance(cfg.get("systems"), list):
                try:
                    cfg = dict(cfg, systems=system_names(cfg["systems"], systems))
                except ValueError as e:
                    err = str(e)
            if err:
                problems.append(f"{section}/{key}: {err}")
                continue
            cfg = dict(cfg)
            if kind != "emulator":
                cfg.update(kind=kind, **SIDE_DEFAULTS)
            cur = table.get(key)
            if cur is None:
                table[key] = cfg
                added.append(key)
            elif not cur.get("custom") and json.dumps(cur, sort_keys=True) != json.dumps(cfg, sort_keys=True):
                cur.clear()
                cur.update(cfg)          # in place: anything holding this dict sees the change
                changed.append(key)
    return added, changed, problems


from . import appdata as _appdata, common as _common, custom as _custom, folders as _folders, net as _net, sources as _sources, thispc as _thispc  # noqa: E402,F401  (used inside functions; imported last)
