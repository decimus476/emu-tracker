# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Unpacking and testing archives; starting other programs."""
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile

from . import classify as _classify


# --------------------------------------------------------------------------
# Unpacking (.zip / .7z / .tar.*) into a ready-to-run folder next to the download
# --------------------------------------------------------------------------
ARCHIVE_EXTS = (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tgz", ".txz", ".tar", ".zip", ".7z")


def archive_stem(name):
    """'pcsx2-v2.4.0-windows-x64.7z' -> 'pcsx2-v2.4.0-windows-x64'; None if not an archive.
    Arch Linux packages (.pkg.tar.zst) are installed with pacman, so they don't count."""
    n = name.lower()
    if _classify.ARCH_PACKAGE_RE.search(n):
        return None
    for ext in ARCHIVE_EXTS:
        if n.endswith(ext):
            return name[:-len(ext)]
    return None


def child_env():
    """The environment for other programs this app starts (7-Zip, kdialog/zenity, the file
    manager). A bundled build (PyInstaller: AppImage, Windows, macOS) points LD_LIBRARY_PATH,
    QT_PLUGIN_PATH, SSL_CERT_FILE... at its own folder. The system's programs then load the
    bundle's older libraries and don't start at all (Arch's 7-Zip: "CXXABI_1.3.15 not found"),
    so every .7z check failed in the AppImage. Here each such setting goes back to what it
    was before the bundle changed it (PyInstaller keeps that in <name>_ORIG), or is removed.
    Returns None (= use the normal environment) when not running as a bundle."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not getattr(sys, "frozen", False) or not bundle:
        return None
    env = {}
    for name, value in os.environ.items():
        if name.startswith("_PYI_") or name.endswith("_ORIG"):
            continue
        if bundle in value:
            value = os.environ.get(name + "_ORIG")
            if not value:
                continue
        env[name] = value
    return env


def _find_7z():
    """Path of a 7-Zip program (7z / 7za / 7zz), or None."""
    for exe in ("7zz", "7z", "7za"):
        if shutil.which(exe):
            return shutil.which(exe)
    for exe in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe",
                "/opt/homebrew/bin/7zz", "/opt/homebrew/bin/7z", "/usr/local/bin/7zz", "/usr/local/bin/7z"):
        if os.path.exists(exe):
            return exe
    return None


def _inside(base, target):
    """True if `target` is inside folder `base` (protects against archives with '../' paths)."""
    base, target = os.path.realpath(base), os.path.realpath(target)
    return target == base or target.startswith(base + os.sep)


def _7z_names(exe, file):
    """The paths inside a .7z, as the 7-Zip program lists them (before anything is unpacked)."""
    r = subprocess.run([exe, "l", "-slt", "-ba", str(file)], capture_output=True, text=True,
                       errors="replace", env=child_env())
    if r.returncode:
        raise RuntimeError("7-Zip couldn't list the archive: " + (r.stderr.strip() or r.stdout.strip())[-300:])
    # -slt prints one "Path = <name>" line per entry; -ba leaves out the archive's own header
    return [line[7:] for line in r.stdout.splitlines() if line.startswith("Path = ")]


def _check_links(dest):
    """After unpacking: refuse the archive if it made a link that points outside `dest`
    (a later entry could otherwise be written through it to somewhere else)."""
    for dirpath, dirnames, filenames in os.walk(dest):
        for name in dirnames + filenames:
            p = os.path.join(dirpath, name)
            if os.path.islink(p) and not _inside(dest, p):
                raise RuntimeError(f"unsafe link in archive: {os.path.relpath(p, dest)} -> {os.readlink(p)}")


def extract_archive(file, dest):
    """Unpack a .zip / .7z / .tar.* file into `dest`, refusing entries that would land
    outside it. .7z needs py7zr or a 7-Zip program.
    """
    n = file.name.lower()
    if n.endswith(".zip"):
        with zipfile.ZipFile(file) as z:
            members = z.infolist()
            for m in members:
                if not _inside(dest, dest / m.filename):
                    raise RuntimeError(f"unsafe path in archive: {m.filename}")
            z.extractall(dest)
            if os.name != "nt":          # zipfile drops Unix permissions; restore them
                for m in members:
                    mode = (m.external_attr >> 16) & 0o777
                    if mode and not m.is_dir():
                        os.chmod(dest / m.filename, mode)
    elif n.endswith(".7z"):
        try:
            import py7zr
        except ImportError:
            py7zr = None
        exe = _find_7z()
        done = False
        if py7zr:
            try:
                with py7zr.SevenZipFile(file) as z:
                    for name in z.getnames():
                        if not _inside(dest, dest / name):
                            raise RuntimeError(f"unsafe path in archive: {name}")
                    z.extractall(dest)
                done = True
            except RuntimeError:
                raise
            except Exception as e:
                if not (exe and _download._unsupported_method(e)):      # 7-Zip can take over
                    if _download._unsupported_method(e):
                        raise RuntimeError("this .7z uses a compression method py7zr can't read - "
                                           "install 7-Zip 23 or newer (7zz) to unpack it") from None
                    raise
                for p in dest.iterdir():                     # clear anything py7zr left
                    _files._remove(p)
        if done:
            pass
        elif exe:
            for name in _7z_names(exe, file):       # the same check py7zr's path makes
                if not _inside(dest, dest / name):
                    raise RuntimeError(f"unsafe path in archive: {name}")
            r = subprocess.run([exe, "x", "-y", f"-o{dest}", str(file)], capture_output=True, text=True,
                               env=child_env())
            if r.returncode:
                raise RuntimeError("7-Zip failed: " + (r.stderr.strip() or r.stdout.strip())[-300:])
        else:
            raise RuntimeError("unpacking .7z needs 7-Zip installed (7z / 7zz on PATH) "
                               "or the py7zr package (pip install py7zr)")
        _check_links(dest)                          # neither py7zr nor the name check covers links
    else:
        try:
            tf = tarfile.open(file)
        except (tarfile.TarError, OSError) as e:
            raise RuntimeError(f"can't open {file.name}: {e}")
        with tf:
            if hasattr(tarfile, "data_filter"):         # Python 3.12+ (and security backports)
                tf.extractall(dest, filter="data")
            else:
                for m in tf.getmembers():
                    if not _inside(dest, dest / m.name) or m.issym() or m.islnk() and \
                            not _inside(dest, dest / m.linkname):
                        raise RuntimeError(f"unsafe path in archive: {m.name}")
                tf.extractall(dest)


def unpack(file):
    """Unpack `file` into a folder next to it, named after it. If the archive holds a
    single top-level folder, that folder's contents are used (no double nesting).
    An existing folder of that name is moved to _archive first, never overwritten."""
    stem = archive_stem(file.name)
    final = file.parent / stem
    tmp = file.parent / f".{stem}.unpacking"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    try:
        extract_archive(file, tmp)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    entries = list(tmp.iterdir())
    src = entries[0] if len(entries) == 1 and entries[0].is_dir() else tmp
    if final.exists():
        _files.archive_or_delete(final, "replaced", prune=False)
    shutil.move(str(src), str(final))
    if src is not tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    _logs.LOG.info(f"unpacked {file} -> {final}")
    return final


from . import download as _download, files as _files, logs as _logs  # noqa: E402,F401  (used inside functions; imported last)
