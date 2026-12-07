# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""--verify: every file against its recorded checksum."""


# --------------------------------------------------------------------------
# --verify: check every downloaded and archived file against its recorded SHA-256
# --------------------------------------------------------------------------
def verify_all(root, kinds=None):
    """Check every file the script has downloaded - current versions (checksums kept in
    each manifest.json) and archived ones (_archive/checksums.sha256) - and report
    files that are missing or whose contents changed. Files with no checksum yet
    (downloaded by older versions of this script, or placed in _archive by hand) get
    one recorded now, so later checks cover them. kinds: only these ("emulator",
    "launcher", "tool" - the app's per-tab button); None = all of them.
    Returns True if nothing is wrong. Raises FolderBusy if another copy of Emu Tracker is
    working on the collection (recording checksums changes manifest.json)."""
    with _lock.COLLECTION_LOCK.hold(root):
        return _verify_all(root, kinds)


def _record_checksums(emu_dir, found):
    """Save checksums worked out by verify ({(channel, file): sha256}) in manifest.json - read
    again first, because a download may have finished while the files were being hashed
    (the app downloads and verifies at the same time) - for files still recorded without one.
    Also brings checksums.sha256 up to date."""
    manifest = _manifest.load_manifest(emu_dir)
    for channel in {c for c, _ in found}:
        if channel not in manifest:
            continue
        st = _manifest.channel_state(manifest, channel)
        for (c, rp), h in found.items():
            rec = st["files"].get(rp)
            if c == channel and rec is not None and not rec.get("sha256"):
                rec["sha256"] = h
        manifest[channel] = st
    if found:
        _manifest.save_manifest(emu_dir, manifest)
    else:
        _manifest.write_current_sums(emu_dir, manifest)      # (collections from before this list existed)


def _verify_all(root, kinds):
    """verify_all's work, done while holding the collection lock."""
    ok = changed = missing = recorded = 0
    problems = []
    if kinds is None:
        bases, skip = _folders.all_folders(root, outermost=True), []
    else:
        # the chosen kinds' folders; another kind's folder inside one of them is left out
        bases = [f for f in dict.fromkeys(_folders.folder_of(root, k) for k in kinds) if f.is_dir()]
        skip = [_folders.folder_of(root, k) for k in ["emulator", *_folders.SIDE_LISTS] if k not in kinds]
        skip = [f for f in skip if f not in bases]
    # each manifest, with the folder its names are shown from (emulators/PCSX2, launchers/ES-DE);
    # not those in a skipped folder that sits inside the folder being searched
    manifests = [(m, base.parent) for base in bases for m in sorted(base.rglob("manifest.json"))
                 if not any(base in f.parents and f in m.parents for f in skip)]
    what = "emulator / launcher / tool" if kinds is None else \
        " / ".join({"emulator": "emulator", "launcher": "launcher", "tool": "tool"}[k] for k in kinds)
    print(f"Verifying files in {len(manifests)} {what} folder(s)\n")
    for mpath, top in manifests:
        emu_dir = mpath.parent
        label = emu_dir.relative_to(top).as_posix()
        manifest = _manifest.load_manifest(emu_dir)
        n_ok = n_bad = 0
        found = {}                               # (channel, file) -> checksum worked out now
        # current files: checksums in the manifest
        for channel in list(manifest):
            st = _manifest.channel_state(manifest, channel)
            for rp, rec in st["files"].items():
                path = emu_dir / rp
                if not path.is_file():
                    missing += 1
                    n_bad += 1
                    problems.append(f"MISSING  {label}/{rp}")
                    continue
                h = _download.sha256_of(path)
                if not rec.get("sha256"):
                    found[(channel, rp)] = h
                    recorded += 1
                elif rec["sha256"] != h:
                    changed += 1
                    n_bad += 1
                    problems.append(f"CHANGED  {label}/{rp}")
                    continue
                ok += 1
                n_ok += 1
        _record_checksums(emu_dir, found)
        # archived files: checksums.sha256 in each _archive folder
        for arch in sorted(d for d in emu_dir.rglob("_archive") if d.is_dir()):
            sums, new = _files.read_sums(arch), {}
            for name in sorted(set(sums) - {f.name for f in arch.iterdir()}):
                missing += 1
                n_bad += 1
                problems.append(f"MISSING  {arch.relative_to(top).as_posix()}/{name}")
            for f in sorted(arch.iterdir()):
                if not f.is_file() or f.name == _files.ARCHIVE_SUMS:
                    continue                    # unpacked folders aren't checked
                h = _download.sha256_of(f)
                if f.name not in sums:
                    new[f.name] = h
                    recorded += 1
                elif sums[f.name] != h:
                    changed += 1
                    n_bad += 1
                    problems.append(f"CHANGED  {arch.relative_to(top).as_posix()}/{f.name}")
                    continue
                ok += 1
                n_ok += 1
            if new:                              # (read again: a download may have archived a file since)
                _files.write_sums(arch, {**new, **_files.read_sums(arch)})
        print(f"  {label:<40} {n_ok} OK" + (f", {n_bad} problem(s)" if n_bad else ""))

    print(f"\nChecked {ok + changed} file(s): {ok} OK, {changed} changed, {missing} missing.")
    if recorded:
        print(f"Recorded checksums for {recorded} file(s) that didn't have one yet "
              f"(they are checked from now on).")
    if problems:
        print("\nProblems:")
        for line in problems:
            print(f"  {line}")
        print("\nCHANGED = the file's contents are not what was downloaded (disk error or the file was")
        print("edited/replaced). MISSING = the file was deleted or moved. To download a current version")
        print("again, delete the damaged file and run the script; archived versions can't be re-downloaded")
        print("by the script.")
    _logs.LOG.info(f"verify: {ok} OK, {changed} changed, {missing} missing, {recorded} newly recorded")
    for line in problems:
        _logs.LOG.warning(f"verify: {line}")
    return not problems


from . import download as _download, files as _files, folders as _folders, lock as _lock, logs as _logs, manifest as _manifest  # noqa: E402,F401  (used inside functions; imported last)
