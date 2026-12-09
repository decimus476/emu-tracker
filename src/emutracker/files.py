# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Downloads into place, archiving old versions, disk space, usage and trimming."""
import os
import re
import shutil
from datetime import datetime
from pathlib import Path


# --------------------------------------------------------------------------
# Download / file management
# --------------------------------------------------------------------------
DISK_MARGIN = 500 * 1024 ** 2      # always leave this much free (500 MB)


def check_disk_space(folder, todo):
    """None if the downloads in `todo` ([(asset, rel path)]) fit on the disk holding
    `folder`, else a message saying how much is needed and free. Unpacking needs room
    for the unpacked copy too (counted as the archive size again - usually a little
    more in reality, which the safety margin covers). Downloads whose size the host
    doesn't announce count as 0."""
    need = sum(a.size or 0 for a, _ in todo)
    if _classify.SETTINGS["unpack"]:
        need += sum(a.size or 0 for a, _ in todo if _unpack.archive_stem(a.name) and not a.extra)
    if not need:
        return None
    probe = folder
    while not probe.exists() and probe != probe.parent:   # first folder that exists
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if need + DISK_MARGIN <= free:
        return None
    return (f"not enough disk space: needs {human(need)} (+{human(DISK_MARGIN)} kept free), "
            f"only {human(free)} free on the drive")


def human(n):
    """A byte count in readable form, e.g. 7.3 MB."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024


def safe_name(name):
    """A filename with characters Windows doesn't allow replaced."""
    return re.sub(r'[<>:"/\\|?*]', "_", name)


def _remove(path):
    """Delete a file or a whole folder."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


ARCHIVE_SUMS = "checksums.sha256"     # in every emulator folder and _archive folder; sha256sum format


def read_sums(arch):
    """{filename: sha256} from an _archive folder's checksums.sha256."""
    sums = {}
    try:
        for line in (arch / ARCHIVE_SUMS).read_text(encoding="utf-8").splitlines():
            m = re.match(r"([0-9a-f]{64}) [ *](.+)$", line.strip())
            if m:
                sums[m.group(2)] = m.group(1)
    except OSError:
        pass
    return sums


def write_sums(arch, sums):
    """Rewrite an _archive folder's checksums.sha256 (the same format as the sha256sum
    tool, so `sha256sum -c checksums.sha256` also checks it)."""
    path = arch / ARCHIVE_SUMS
    if not sums:
        path.unlink(missing_ok=True)
        return
    _common.write_safely(path, "".join(f"{h} *{n}\n" for n, h in sorted(sums.items())))


def archive_or_delete(path, old_version, prune, sha256=None):
    """Retire an old file or unpacked folder: delete it, or move it to _archive/ next to it.
    An archived file's SHA-256 (the one recorded when it was downloaded, or worked out
    now) is added to _archive/checksums.sha256, so --verify can check it later."""
    if not path.exists():
        return
    if prune:
        _remove(path)
        _logs.LOG.info(f"deleted {path}")
        return
    arch = path.parent / "_archive"
    arch.mkdir(exist_ok=True)
    target = arch / f"{safe_name(old_version)}__{path.name}"
    if target.exists():
        if path.is_file() and target.is_file() and target.stat().st_size == path.stat().st_size:
            _remove(target)                  # the same file archived before (e.g. after --force)
        else:                                # a different build with the same version name
            stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d_%H%M%S")
            target = arch / f"{safe_name(old_version)}_{stamp}__{path.name}"
            if target.exists():
                _remove(target)
    shutil.move(str(path), str(target))
    os.utime(target)                     # archive time = now (used by the keep-last-N limit)
    _logs.LOG.info(f"archived {path} -> {target}")
    if target.is_file():
        sums = read_sums(arch)
        sums[target.name] = sha256 or _download.sha256_of(target)
        write_sums(arch, sums)
    prune_archive(arch)


def path_size(path):
    """Bytes used by a file, or by everything in a folder (links aren't followed)."""
    try:
        if path.is_symlink() or not path.is_dir():
            return path.lstat().st_size
    except OSError:
        return 0
    total = 0
    for dp, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return total


def folder_usage(folder):
    """(current, archived) bytes in an emulator's folder: old versions are whatever is
    inside an _archive folder, everything else counts as current."""
    current = archived = 0
    for dp, _dirs, files in os.walk(folder):
        old = "_archive" in Path(dp).relative_to(folder).parts
        for f in files:
            try:
                n = os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                continue
            if old:
                archived += n
            else:
                current += n
    return current, archived


def prune_archive(arch, keep=None, dry_run=False):
    """Keep only the newest `keep` (default SETTINGS['keep_archived']; 0 = all) versions in
    an _archive folder. Files are named '<version>__<file>', so everything with one prefix
    is one version. Returns [(version, bytes)] removed - or, with dry_run, that would be."""
    keep = _classify.SETTINGS["keep_archived"] if keep is None else keep
    if not keep or not arch.is_dir():
        return []
    groups = {}
    for p in arch.iterdir():
        groups.setdefault(p.name.split("__", 1)[0] if "__" in p.name else p.name, []).append(p)
    groups.pop(ARCHIVE_SUMS, None)       # the checksum list isn't a version
    newest_first = sorted(groups, key=lambda v: max(p.lstat().st_mtime for p in groups[v]), reverse=True)
    if not newest_first[keep:]:
        return []
    gone = [(ver, sum(path_size(p) for p in groups[ver])) for ver in newest_first[keep:]]
    if dry_run:
        return gone
    sums = read_sums(arch)
    for ver in newest_first[keep:]:
        for p in groups[ver]:
            _remove(p)
            sums.pop(p.name, None)
            _logs.LOG.info(f"removed archived {p} (keeping the last {keep} versions)")
        print(f"    (removed archived version {ver} - keeping the last {keep})")
    write_sums(arch, sums)
    return gone


def trim_archives(root, keep=None, dry_run=False):
    """Apply the keep-last-N limit to every _archive folder now - emulators, launchers and
    tools (it otherwise only runs when another old version is archived).
    Returns (versions, bytes) freed."""
    versions = freed = 0
    ours = {}                       # entry folder -> its own _archive folders (_delete.archive_folders)
    for base, arch in sorted((base, a) for base in _folders.all_folders(root, outermost=True)
                             for a in base.rglob("_archive")):
        if arch.parent != base:     # (an _archive beside the entries holds whole old folders)
            entry = base / arch.relative_to(base).parts[0]
            if entry not in ours:
                ours[entry] = set(_delete.archive_folders(entry))
            if arch not in ours[entry]:
                continue            # came with a program: not Emu Tracker's to trim
        if arch.is_dir() and not arch.is_symlink():
            gone = prune_archive(arch, keep, dry_run)
            versions += len(gone)
            freed += sum(n for _v, n in gone)
    return versions, freed


def show_usage(root):
    """A table of the space each emulator / launcher / tool folder uses, biggest first."""
    root = Path(root)
    rows = []
    bases = _folders.all_folders(root)
    for base in bases:
        for d in sorted(base.iterdir()):
            if d.is_dir() and not d.name.startswith((".", "_")) and d not in bases:
                cur, arch = folder_usage(d)
                if cur or arch:                   # named from the folder above: emulators/PCSX2
                    rows.append((d.relative_to(base.parent).as_posix(), cur, arch))
    if not rows:
        print(f"Nothing downloaded in {root.parent} yet.")
        return
    rows.sort(key=lambda r: r[1] + r[2], reverse=True)
    width = max(len(r[0]) for r in rows)
    print(f"{'Folder':<{width}}  {'Current':>10}  {'Old versions':>12}  {'Total':>10}")
    for name, cur, arch in rows:
        print(f"{name:<{width}}  {human(cur):>10}  {human(arch) if arch else '-':>12}  {human(cur + arch):>10}")
    cur, arch = sum(r[1] for r in rows), sum(r[2] for r in rows)
    print(f"{'All':<{width}}  {human(cur):>10}  {human(arch) if arch else '-':>12}  {human(cur + arch):>10}")


from . import classify as _classify, common as _common, delete as _delete, download as _download, folders as _folders, logs as _logs, unpack as _unpack  # noqa: E402,F401  (used inside functions; imported last)
