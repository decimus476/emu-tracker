# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Source health: which download sources keep failing (source_status.json)."""
import json
import threading
from datetime import datetime


# --------------------------------------------------------------------------
# Source health: which download sources keep failing (saved in source_status.json)
# --------------------------------------------------------------------------
STATUS_FILE = "source_status.json"
FAIL_ALERT = 3                   # this many failed runs in a row = flagged as "keeps failing"
NOT_SOURCE_PROBLEMS = ("no disk space",)


def not_the_sources_fault(error):
    """True for a failure the source can't help: refused by a rate limit (GitHub's hourly
    checks, or any site's HTTP 429 "too many requests")."""
    return _common.RATE_LIMITED in error or "HTTP Error 429" in error


def load_status(root):
    """{"<kind>:<name>:<channel>": {"fails", "since", "error", "last_ok"}} from source_status.json."""
    try:
        return json.loads((root / STATUS_FILE).read_text())
    except (OSError, ValueError):
        return {}


def status_key(cfg, nightly):
    """The source_status.json key for a source: '<kind>:<name>:<channel>'."""
    return f"{cfg.get('kind', 'emulator')}:{cfg['name']}:{'nightly' if nightly else 'stable'}"


# Sources are checked in parallel; each check reads source_status.json, changes its own
# entry and writes the file back. Taking turns stops one check overwriting another's result.
_STATUS_LOCK = threading.Lock()


def record_status(root, cfg, nightly, status, error=""):
    """Remember whether this check of a source worked. A success resets the count; each
    failure adds one. Entries without a source (manual / retired) and failures that
    aren't the source's fault (disk full, rate limits) are left alone."""
    if cfg.get("manual") or cfg.get("retired") or status in NOT_SOURCE_PROBLEMS \
            or (status == "failed" and not_the_sources_fault(error)):
        return
    with _STATUS_LOCK:
        _record_status(root, cfg, nightly, status, error)


def _record_status(root, cfg, nightly, status, error):
    """record_status's work, done while holding _STATUS_LOCK."""
    data = load_status(root)
    key = status_key(cfg, nightly)
    st = data.get(key, {})
    now = datetime.now().isoformat(timespec="seconds")
    if status == "failed":
        st["fails"] = st.get("fails", 0) + 1
        st.setdefault("since", now)
        st["error"] = (error or "a download failed - see emutracker.log")[:300]
    else:
        st = {"fails": 0, "last_ok": now}
    data[key] = st if st.get("fails") else {"fails": 0, "last_ok": st.get("last_ok", now)}
    try:
        _common.write_safely(root / STATUS_FILE, json.dumps(data, indent=2))
    except OSError:
        pass


def failing_sources(root, cfgs=None):
    """[(display name, status entry)] for sources that failed FAIL_ALERT+ runs in a row,
    limited to `cfgs` ([(cfg, nightly)]) when given."""
    data = load_status(root)
    keys = None if cfgs is None else {status_key(c, n) for c, n in cfgs}
    out = []
    for key, st in sorted(data.items()):
        if st.get("fails", 0) >= FAIL_ALERT and (keys is None or key in keys):
            _kind, name, channel = key.split(":", 2)
            out.append((name + ("" if channel == "stable" else f" ({channel})"), st))
    return out


def report_failing(root, cfgs):
    """Print the sources in this run that keep failing, with their last error."""
    bad = failing_sources(root, cfgs)
    if not bad:
        return
    print(f"\n!! These download sources have failed {FAIL_ALERT} or more runs in a row - the project")
    print("   may have moved its downloads, been taken down, or changed its website:")
    for name, st in bad:
        print(f"   - {name}: {st['fails']} runs since {st.get('since', '?')[:10]}"
              + (f", last worked {st['last_ok'][:10]}" if st.get("last_ok") else ""))
        print(f"       last error: {_reference._clip(st.get('error', '?'), 100)}")
    _logs.LOG.warning("sources failing repeatedly: " + ", ".join(n for n, _ in bad))


def list_local(root):
    """--list: what is on disk for every emulator, launcher and tool, and any failing sources."""
    status = load_status(root)
    for cfg in _lists.EMULATORS.values():
        _list_one(root, cfg, status)
    for kind, side in _folders.SIDE_LISTS.items():
        print(f"\n{side['title']} ({_folders.folder_of(root, kind).name}/):")
        for cfg in side["table"].values():
            _list_one(_folders.folder_of(root, kind), cfg, status)


def _list_one(root, cfg, status=None):
    """One emulator's lines for --list: versions on disk per channel and OS, plus a
    warning if its source has been failing."""
    manifest = _manifest.load_manifest(root / cfg["name"])
    if not manifest:
        print(f"{cfg['name']:<18} not downloaded")
        return
    for channel in manifest:
        st = _manifest.channel_state(manifest, channel)
        by_os = {}
        for rp, r in st["files"].items():
            by_os.setdefault(_manifest.record_os(rp, r), set()).add(r.get("version") or "?")
        versions = "; ".join(f"{o}: {', '.join(sorted(v))}" for o, v in sorted(by_os.items()))
        label = cfg.get("nightly_label", channel) if channel == "nightly" else channel
        print(f"{cfg['name']:<18} {label:<11} checked {str(st.get('checked', '?'))[:19]}  "
              f"[{len(st['files'])} files]  {versions or st.get('version', '?')}")
        h = (status or {}).get(status_key(cfg, channel == "nightly"))
        if h and h.get("fails"):
            print(f"{'':<18} {'':<11} !! failed the last {h['fails']} run(s)"
                  + (f" - last worked {h['last_ok'][:10]}" if h.get("last_ok") else "")
                  + f": {_reference._clip(h.get('error', '?'), 70)}")


from . import common as _common, folders as _folders, lists as _lists, logs as _logs, manifest as _manifest, reference as _reference  # noqa: E402,F401  (used inside functions; imported last)
