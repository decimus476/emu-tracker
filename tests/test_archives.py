# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Unpacking: an archive must never write outside the folder it is unpacked into, whichever
way it is unpacked (zipfile, tarfile, py7zr or the 7-Zip program).

data/dotdot.7z holds one file stored as "../evil.txt". It was made with py7zr
(z.write("evil.txt", arcname="../evil.txt")), because 7-Zip itself won't store such a name.

Run from the project folder:  python3 -m unittest discover -s tests
"""
import _isolate  # noqa: F401  (first: throwaway settings folders)
import io
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from emutracker import tracker as T  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"


class TempFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.dest = self.dir / "dest"
        self.dest.mkdir()

    def nothing_escaped(self):
        """Only 'dest' and the archive itself are in the temporary folder."""
        extra = {p.name for p in self.dir.iterdir()} - {"dest"} - {p.name for p in self.dir.glob("*.*")}
        self.assertEqual(extra, set())
        self.assertFalse((self.dir / "evil.txt").exists())


class Zip(TempFolder):
    def make(self, entries):
        path = self.dir / "a.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in entries.items():
                z.writestr(name, data)
        return path

    def test_normal(self):
        T.extract_archive(self.make({"emu/emu.exe": "x", "emu/readme": "y"}), self.dest)
        self.assertEqual((self.dest / "emu" / "emu.exe").read_text(), "x")

    def test_dotdot_refused(self):
        with self.assertRaises(RuntimeError):
            T.extract_archive(self.make({"../evil.txt": "x"}), self.dest)
        self.nothing_escaped()


class Tar(TempFolder):
    def make(self, members):
        path = self.dir / "a.tar.gz"
        with tarfile.open(path, "w:gz") as tf:
            for info, data in members:
                tf.addfile(info, io.BytesIO(data) if data is not None else None)
        return path

    def file(self, name, data=b"x"):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        return info, data

    def link(self, name, target):
        info = tarfile.TarInfo(name)
        info.type, info.linkname = tarfile.SYMTYPE, target
        return info, None

    def test_normal(self):
        T.extract_archive(self.make([self.file("emu/emu")]), self.dest)
        self.assertTrue((self.dest / "emu" / "emu").is_file())

    def test_dotdot_refused(self):
        with self.assertRaises((RuntimeError, tarfile.TarError)):
            T.extract_archive(self.make([self.file("../evil.txt")]), self.dest)
        self.nothing_escaped()

    def test_link_outside_then_write_through_it(self):
        # a link to the folder above, then a file "through" the link
        with self.assertRaises((RuntimeError, tarfile.TarError)):
            T.extract_archive(self.make([self.link("out", ".."), self.file("out/evil.txt")]), self.dest)
        self.nothing_escaped()


class TarOlderPython(Tar):
    """The same, as on Pythons without tarfile's "data" filter (before 3.12, unless a security
    update added it), where extract_archive checks each entry itself."""
    class NoFilter:
        """tarfile, as emu_tracker sees it, minus the filter (tarfile itself still needs it)."""
        def __getattr__(self, name):
            if name == "data_filter":
                raise AttributeError(name)
            return getattr(tarfile, name)

    def setUp(self):
        super().setUp()
        hide = mock.patch.object(sys.modules["emutracker.unpack"], "tarfile", self.NoFilter())   # where extract_archive is
        hide.start()
        self.addCleanup(hide.stop)


@unittest.skipUnless(T._find_7z(), "needs the 7-Zip program (7z / 7zz)")
class SevenZipProgram(TempFolder):
    """The 7-Zip program path: py7zr is hidden, as on a computer without it."""
    def setUp(self):
        super().setUp()
        hide = mock.patch.dict(sys.modules, {"py7zr": None})
        hide.start()
        self.addCleanup(hide.stop)

    def test_dotdot_refused_before_7zip_runs(self):
        archive = self.dir / "dotdot.7z"
        shutil.copy(DATA / "dotdot.7z", archive)
        with mock.patch.object(T.subprocess, "run", wraps=T.subprocess.run) as run:
            with self.assertRaisesRegex(RuntimeError, "unsafe path"):
                T.extract_archive(archive, self.dest)
        self.assertEqual([c.args[0][1] for c in run.call_args_list], ["l"])    # listed, never unpacked
        self.nothing_escaped()

    def test_normal(self):
        src = self.dir / "src"
        (src / "emu").mkdir(parents=True)
        (src / "emu" / "emu.exe").write_text("x")
        archive = self.dir / "a.7z"
        T.subprocess.run([T._find_7z(), "a", str(archive), "emu"], cwd=src, capture_output=True, check=True)
        T.extract_archive(archive, self.dest)
        self.assertEqual((self.dest / "emu" / "emu.exe").read_text(), "x")


@unittest.skipIf(os.name == "nt", "making links needs extra rights on Windows")
class CheckLinks(TempFolder):
    def test_inside_is_fine(self):
        (self.dest / "real").write_text("x")
        os.symlink("real", self.dest / "link")
        T._check_links(self.dest)

    def test_outside_refused(self):
        sub = self.dest / "sub"
        sub.mkdir()
        os.symlink("../..", sub / "up")
        with self.assertRaisesRegex(RuntimeError, "unsafe link"):
            T._check_links(self.dest)
        os.remove(sub / "up")
        os.symlink("/etc", sub / "abs")
        with self.assertRaisesRegex(RuntimeError, "unsafe link"):
            T._check_links(self.dest)


class Unpack(TempFolder):
    def test_what_is_unpacked(self):
        self.assertEqual(T.archive_stem("emu-1.0-linux.tar.zst"), "emu-1.0-linux")
        # an Arch package is installed with pacman, not unpacked into a program folder
        self.assertIsNone(T.archive_stem("irori-1.5.0-1-x86_64.pkg.tar.zst"))
        self.assertIsNone(T.archive_stem("emu-1.0-1-any.pkg.tar.xz"))

    def test_single_top_folder_is_not_doubled(self):
        path = self.dir / "emu-1.0.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("emu-1.0/emu.exe", "x")
        final = T.unpack(path)
        self.assertEqual(final, self.dir / "emu-1.0")
        self.assertTrue((final / "emu.exe").is_file())

    def test_a_refused_archive_leaves_nothing(self):
        path = self.dir / "bad.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("../evil.txt", "x")
        with self.assertRaises(RuntimeError):
            T.unpack(path)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["bad.zip", "dest"])


class ForceWithUnpacking(TempFolder):
    """--force downloads the release you already have again. Its unpacked folder is the same
    version, so it stays where it is (it may hold saves) - not put in _archive as if it were
    an older version (where it would count towards "keep the last N" and push a real old
    version out)."""
    def zip_bytes(self):
        path = self.dir / "src.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("emu.exe", "x")
        return path.read_bytes()

    def test_force_keeps_the_unpacked_folder(self):
        data = self.zip_bytes()
        asset = T.Asset("emu-1.0-windows.zip", "https://example.invalid/emu-1.0-windows.zip", "Windows", len(data))
        rel = T.Release("1.0", "k1", [asset])
        cfg = {"name": "Emu", "source": "static"}

        def fake_download(a, dest_dir, progress):
            dest_dir.mkdir(parents=True, exist_ok=True)
            part = dest_dir / (a.name + ".part")
            part.write_bytes(data)
            return part, T.sha256_of(part)
        with mock.patch.dict(T.SETTINGS, {"unpack": True, "layout": "flat"}), \
                mock.patch.object(T, "download_part", fake_download), mock.patch("builtins.print"):
            T.process(cfg, self.dest, ["Windows"], [], False, False, False, rel=rel)
            emu = self.dest / "Emu"
            (emu / "emu-1.0-windows" / "save.dat").write_text("my save")          # a portable save
            T.process(cfg, self.dest, ["Windows"], [], False, True, False, rel=rel)     # --force
        self.assertEqual((emu / "emu-1.0-windows" / "save.dat").read_text(), "my save")
        self.assertEqual(T.load_manifest(emu)["stable"]["files"]["emu-1.0-windows.zip"]["unpacked"],
                         "emu-1.0-windows")
        archived = [p.name for p in (emu / "_archive").iterdir()] if (emu / "_archive").exists() else []
        self.assertEqual(archived, [])


if __name__ == "__main__":
    unittest.main()
