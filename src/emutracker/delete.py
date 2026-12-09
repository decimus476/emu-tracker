# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""An entry's files, and deleting them by hand: one file, or everything (1.9.0+).

Shared by the app's Files window, the command line's --delete-files and the web UI.
    stored_files(folder)            what's there: the current files (per channel, from
                                    manifest.json) and the older versions in _archive folders
    delete_file(root, folder, path) delete one of them
    delete_all(root, folder)        delete every one of them
Only files the listing shows can be deleted, so a made-up path can't reach anything else,
and links pointing out of the folder are neither listed nor followed. Deleting takes the
collection lock (FolderBusy if another copy of Emu Tracker has it) and keeps manifest.json
and the checksum lists in step. Files Emu Tracker didn't download are left alone.

What happens next: the app's Update / Update all only replace files you have, so deleted
files stay deleted until you press Download; a plain command-line run (and the app's hoard
collections) download every wanted file, so they come back on the next run.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

ARCHIVE = "_archive"


@dataclass
class StoredFile:
    path: str                 # from the entry's folder, with "/" (what delete_file takes)
    name: str                 # what's shown: Windows/pcsx2.7z (an archived one without its version)
    size: int = 0
    version: str = ""
    channel: str = ""         # "stable" / "nightly" for a current file, "" for an older version
    folder: bool = False      # an unpacked folder

    @property
    def archived(self):
        return not self.channel


@dataclass
class Stored:
    folder: Path
    current: list = field(default_factory=list)   # [(channel, [StoredFile])], channels with files
    older: list = field(default_factory=list)     # [(version, [StoredFile])], newest first

    @property
    def files(self):
        return [f for _, fs in self.current + self.older for f in fs]

    @property
    def size(self):
        return sum(f.size for f in self.files)

    @property
    def empty(self):
        return not self.current and not self.older


def _inside(folder, p):
    """p is a real file or folder inside folder, not a link leading somewhere else."""
    try:
        return not p.is_symlink() and p.resolve().is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return False


def archive_folders(folder):
    """The _archive folders Emu Tracker made in an entry's folder (beside the files it
    archived, at any depth: Windows/_archive, nightly/Linux/_archive...). Not one that came
    with a program: inside a folder unpacked from a download, or inside an archived one."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    manifest = _manifest.load_manifest(folder)
    unpacked = [folder / rec["unpacked"] for ch in ("stable", "nightly")
                for rec in _manifest.channel_state(manifest, ch)["files"].values() if rec.get("unpacked")]
    out = []
    for arch in sorted(folder.rglob(ARCHIVE)):
        if not arch.is_dir() or not _inside(folder, arch):
            continue
        if ARCHIVE in arch.relative_to(folder).parts[:-1]:      # inside an archived (unpacked) folder
            continue
        if any(arch.is_relative_to(u) for u in unpacked):
            continue
        out.append(arch)
    return out


def stored_files(folder):
    """An entry's files in `folder` (its own folder, e.g. emulators/PCSX2): see Stored."""
    folder = Path(folder)
    out = Stored(folder)
    if not folder.is_dir():
        return out
    manifest = _manifest.load_manifest(folder)
    for channel in ("stable", "nightly"):
        files = []
        for rp, rec in sorted(_manifest.channel_state(manifest, channel)["files"].items()):
            p = folder / rp
            if p.exists() and _inside(folder, p):
                size = _files.path_size(p)
                unpacked = rec.get("unpacked") and folder / rec["unpacked"]
                if unpacked and unpacked.exists() and _inside(folder, unpacked):
                    size += _files.path_size(unpacked)          # goes with it
                files.append(StoredFile(rp, rp, size, rec.get("version", ""), channel, p.is_dir()))
        if files:
            out.current.append((channel, files))

    versions = {}                                 # version -> ([StoredFile], newest time)
    for arch in archive_folders(folder):
        sub = arch.parent.relative_to(folder).as_posix()
        for p in sorted(arch.iterdir()):
            if p.name == _files.ARCHIVE_SUMS or not _inside(folder, p):
                continue
            version, _, name = p.name.partition("__")
            if not name:
                version, name = "", p.name
            try:
                when = p.lstat().st_mtime
            except OSError:
                continue
            files, newest = versions.get(version, ([], 0))
            files.append(StoredFile(p.relative_to(folder).as_posix(), name if sub == "." else f"{sub}/{name}",
                                    _files.path_size(p), version, "", p.is_dir()))
            versions[version] = (files, max(newest, when))
    for version, (files, _) in sorted(versions.items(), key=lambda v: v[1][1], reverse=True):
        out.older.append((version, sorted(files, key=lambda f: f.name)))
    return out


def find(folder, path):
    """The StoredFile at `path` (as stored_files gives it), or None."""
    if not path or "\\" in path or os.path.isabs(path):
        return None
    return next((f for f in stored_files(folder).files if f.path == path), None)


def _remove_empty(folder, start):
    """Remove empty folders from `start` up to and including `folder`."""
    d = start
    while d == folder or folder in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def _delete(folder, manifest, f):
    """Delete one listed file (no lock, manifest saved by the caller)."""
    p = folder / f.path
    if f.archived:
        _files._remove(p)
        sums = _files.read_sums(p.parent)
        if sums.pop(p.name, None) is not None:
            _files.write_sums(p.parent, sums)
        _remove_empty(folder, p.parent)
    else:
        st = _manifest.channel_state(manifest, f.channel)
        rec = st["files"].pop(f.path, {})
        unpacked = rec.get("unpacked") and folder / rec["unpacked"]
        if unpacked and unpacked.exists() and _inside(folder, unpacked):
            _files._remove(unpacked)
        _files._remove(p)
        manifest[f.channel] = st
        _remove_empty(folder, p.parent)
    _logs.LOG.info(f"deleted by hand: {p} ({_files.human(f.size)})")


def _save(folder, manifest):
    """Save the manifest after deleting; with no current files left, a folder that's now
    empty but for it goes too."""
    has_files = any(_manifest.channel_state(manifest, ch)["files"] for ch in manifest)
    if has_files or any(p.name not in ("manifest.json", _files.ARCHIVE_SUMS) for p in folder.iterdir()):
        _manifest.save_manifest(folder, manifest)
    else:
        (folder / "manifest.json").unlink(missing_ok=True)
        (folder / _files.ARCHIVE_SUMS).unlink(missing_ok=True)
        _remove_empty(folder, folder)


def delete_file(root, folder, path):
    """Delete one of the files stored_files lists (`path` as it gives it). Returns the
    StoredFile deleted; FileNotFoundError if the listing has no such file, FolderBusy if
    another copy of Emu Tracker is working on the collection (`root`)."""
    folder = Path(folder)
    with _lock.COLLECTION_LOCK.hold(root):
        f = find(folder, path)
        if f is None:
            raise FileNotFoundError(f"not one of the files in {folder}: {path}")
        manifest = _manifest.load_manifest(folder)
        _delete(folder, manifest, f)
        if folder.is_dir():
            _save(folder, manifest)
        return f


def delete_all(root, folder):
    """Delete every file stored_files lists - current and older versions. Returns the
    Stored listing that was deleted (its .files, .size). Files Emu Tracker didn't download
    stay, and so does the folder if anything is left in it."""
    folder = Path(folder)
    with _lock.COLLECTION_LOCK.hold(root):
        listing = stored_files(folder)
        if listing.empty:
            return listing
        manifest = _manifest.load_manifest(folder)
        for f in listing.files:
            _delete(folder, manifest, f)
        if folder.is_dir():
            _save(folder, manifest)
        return listing


from . import files as _files, lock as _lock, logs as _logs, manifest as _manifest  # noqa: E402,F401  (used inside functions; imported last)
