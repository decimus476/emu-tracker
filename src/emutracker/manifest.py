# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""manifest.json and checksums.sha256 for each entry."""
import json
import re
import shutil


# --------------------------------------------------------------------------
# Manifest (per emulator)
#
#   {"stable": {"version": ..., "key": ..., "checked": ...,
#               "files": {"Windows/foo.7z": {"key": ..., "version": ..., "sig": ...}, ...}}}
#
# Each file remembers which release it came from, so a run limited with --os or
# --linux-formats only replaces files in the folders it covers; the rest keep their
# own version until a run that includes them.
# --------------------------------------------------------------------------
def load_manifest(emu_dir):
    """An emulator folder's manifest.json as a dict ({} if missing or damaged)."""
    p = emu_dir / "manifest.json"
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            pass
    return {}


def save_manifest(emu_dir, manifest):
    """Write an emulator folder's manifest.json (and its checksums.sha256)."""
    emu_dir.mkdir(parents=True, exist_ok=True)
    _common.write_safely(emu_dir / "manifest.json", json.dumps(manifest, indent=2))
    write_current_sums(emu_dir, manifest)


def write_current_sums(emu_dir, manifest):
    """checksums.sha256 in an emulator's folder: the current files and their SHA-256, in
    the sha256sum format with paths from that folder - so a copy of the collection can be
    checked anywhere, without this app: cd <folder> && sha256sum -c checksums.sha256
    (old versions have their own list in each _archive folder)."""
    sums = {}
    for channel in manifest:
        for rp, rec in channel_state(manifest, channel)["files"].items():
            if rec.get("sha256") and (emu_dir / rp).is_file():      # unpacked folders aren't listed
                sums[rp] = rec["sha256"]
    try:
        _files.write_sums(emu_dir, sums)
    except OSError as e:
        print(f"    (couldn't write {emu_dir / _files.ARCHIVE_SUMS}: {e})")


def channel_state(manifest, channel):
    """Return the channel's state, converting manifests written by older versions
    of this script (a flat "files" list plus "pending_old")."""
    st = dict(manifest.get(channel) or {})
    files = st.get("files")
    if isinstance(files, list):
        # Older keys ended in "|flathub:<ver>"; that part is no longer in the key.
        key = re.sub(r"\|flathub:[^|]*$", "", st.get("key", ""))
        recs = {rp: {"key": key, "version": st.get("version") or "old"} for rp in files}
        for rp in st.get("pending_old", []):      # old files whose replacement hadn't finished
            recs.setdefault(rp, {"key": "", "version": st.get("old_version") or "old"})
        files = recs
    st["files"] = dict(files or {})
    st.pop("pending_old", None)
    st.pop("old_version", None)
    return st


def file_group(rp, os_name=None):
    """The 'slot' a file belongs to: its OS, plus the package type on Linux (or the
    extras category). A new release only retires old files in slots it actually
    delivered new files to."""
    parts = rp.split("/")
    os_name = os_name or parts[0]
    if "extras" in parts[:-1]:           # [<OS>/][nightly/]extras/<category>/<file>
        return (os_name, "extras:" + parts[parts.index("extras") + 1])
    return (os_name, _classify.linux_format(rp) if os_name == "Linux" else "")


def record_os(rp, rec):
    """A file's OS. Records written before the folder-layout option have no "os"
    field; those files are always in an OS folder, so it is the first folder."""
    return rec.get("os") or rp.split("/", 1)[0]


def layout_path(rp, os_name, layout):
    """Where a file (or unpacked folder) belongs under `layout`."""
    rest = rp[len(os_name) + 1:] if rp.startswith(os_name + "/") else rp
    return f"{os_name}/{rest}" if layout == "by_os" else rest


def relayout(emu_dir, records, layout, dry_run):
    """Move files saved under the other folder layout to where `layout` puts them, so
    switching layout never downloads anything again. Old _archive folders stay where
    they are. Returns {new path: old path} for files a dry run did not move."""
    moved, pending, left = 0, {}, set()
    for rp in list(records):
        rec = records[rp]
        os_name = record_os(rp, rec)
        new = layout_path(rp, os_name, layout)
        if new == rp:
            rec["os"] = os_name
            continue
        src, dst = emu_dir / rp, emu_dir / new
        if new in records or dst.exists():
            print(f"    (can't move {rp} to {new}: something is already there - left in place)")
            rec["os"] = os_name
            continue
        if dry_run:
            pending[new] = rp
        elif src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            left.add(src.parent)
            unpacked = rec.get("unpacked")
            if unpacked and (emu_dir / unpacked).exists():
                new_unpacked = layout_path(unpacked, os_name, layout)
                if not (emu_dir / new_unpacked).exists():
                    shutil.move(str(emu_dir / unpacked), str(emu_dir / new_unpacked))
                    rec["unpacked"] = new_unpacked
            _logs.LOG.info(f"moved {src} -> {dst} (folder layout: {layout})")
            moved += 1
        del records[rp]
        records[new] = dict(rec, os=os_name)
    if moved:
        print(f"    (moved {moved} file(s) to the new folder layout)")
        # remove folders the move left empty (an OS folder with _archive inside stays)
        for d in sorted(left, key=lambda p: -len(p.parts)):
            while d != emu_dir and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
    if pending:
        print(f"    ({len(pending)} file(s) will move to the new folder layout on the next real run)")
    return pending


from . import classify as _classify, common as _common, files as _files, logs as _logs  # noqa: E402,F401  (used inside functions; imported last)
