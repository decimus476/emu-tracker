# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Files the script keeps: safe writes, manifests, source_status.json, the folder layout and
the one-copy-at-a-time lock. Everything happens in temporary folders.

Run from the project folder:  python3 -m unittest discover -s tests
"""
import _isolate  # noqa: F401  (first: throwaway settings folders)
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from emutracker import tracker as T  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent


class TempFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class WriteSafely(TempFolder):
    def test_writes_and_replaces(self):
        p = self.dir / "a.json"
        T.write_safely(p, "one")
        T.write_safely(p, "two")
        self.assertEqual(p.read_text(encoding="utf-8"), "two")
        self.assertEqual(sorted(x.name for x in self.dir.iterdir()), ["a.json"])   # no temp file left

    def test_a_failed_write_keeps_the_old_file(self):
        p = self.dir / "a.json"
        T.write_safely(p, "good")
        with self.assertRaises(TypeError):
            T.write_safely(p, 12345)              # fails part-way: after the temp file is opened
        self.assertEqual(p.read_text(encoding="utf-8"), "good")
        self.assertEqual(sorted(x.name for x in self.dir.iterdir()), ["a.json"])

    def test_makes_the_folder(self):
        T.write_safely(self.dir / "new" / "a.txt", "x")
        self.assertTrue((self.dir / "new" / "a.txt").is_file())


class Manifest(TempFolder):
    def test_round_trip_and_checksums(self):
        emu = self.dir / "Emu"
        (emu / "Windows").mkdir(parents=True)
        (emu / "Windows" / "emu.zip").write_bytes(b"data")
        manifest = {"stable": {"key": "k1", "files": {"Windows/emu.zip": {"key": "k1", "sha256": "ab" * 32}}}}
        T.save_manifest(emu, manifest)
        self.assertEqual(T.load_manifest(emu), manifest)
        self.assertIn("Windows/emu.zip", (emu / T.ARCHIVE_SUMS).read_text())

    def test_damaged_or_missing_is_empty(self):
        emu = self.dir / "Emu"
        self.assertEqual(T.load_manifest(emu), {})
        emu.mkdir()
        (emu / "manifest.json").write_text('{"stable": {"files"')      # cut off half-way
        self.assertEqual(T.load_manifest(emu), {})


class SourceStatus(TempFolder):
    def test_parallel_checks_all_recorded(self):
        # sources are checked a few at a time; no result may overwrite another's
        threads = [threading.Thread(target=T.record_status,
                                    args=(self.dir, {"name": f"Emu{i}"}, False, "failed", "boom"))
                   for i in range(40)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        data = T.load_status(self.dir)
        self.assertEqual(len(data), 40)
        self.assertTrue(all(st["fails"] == 1 for st in data.values()))

    def test_success_resets(self):
        cfg = {"name": "Emu"}
        T.record_status(self.dir, cfg, False, "failed", "boom")
        T.record_status(self.dir, cfg, False, "failed", "boom")
        self.assertEqual(T.load_status(self.dir)[T.status_key(cfg, False)]["fails"], 2)
        T.record_status(self.dir, cfg, False, "updated")
        self.assertEqual(T.load_status(self.dir)[T.status_key(cfg, False)]["fails"], 0)


class FolderLayout(TempFolder):
    def test_main_folder_is_not_an_emulators_folder(self):
        # the main folder holds emulators/ and launchers/ (and a log, from a mixed-up run)
        for name in ("emulators", "launchers", "tools"):
            (self.dir / name).mkdir()
        (self.dir / T.LOG_FILE).write_text("")
        self.assertFalse(T.is_emulators_folder(self.dir))

    def test_old_emulators_folders(self):
        (self.dir / T.SELECTION_FILE).write_text("{}")
        self.assertTrue(T.is_emulators_folder(self.dir))
        other = self.dir / "old"
        (other / "_Launchers").mkdir(parents=True)
        self.assertTrue(T.is_emulators_folder(other))

    def test_an_empty_folder_is_not(self):
        self.assertFalse(T.is_emulators_folder(self.dir))

    def test_exact_names(self):
        # on drives that ignore case, "Launchers" would also be found as "launchers";
        # _exact_names only counts the name as it is really spelt
        (self.dir / "launchers").mkdir()
        self.assertEqual(T._exact_names(self.dir, ["Launchers"]), [])
        self.assertTrue(T._exact_names(self.dir, ["launchers"]))

    def test_default_folders(self):
        saved = dict(T.FOLDERS)
        self.addCleanup(lambda: (T.FOLDERS.clear(), T.FOLDERS.update(saved)))
        root = T.set_folders(self.dir)
        self.assertEqual(root, self.dir / "emulators")
        self.assertEqual(T.folder_of(root, "launcher"), self.dir / "launchers")
        self.assertEqual(T.folder_of(root, "tool"), self.dir / "tools")

    def _layout(self, *names):
        saved = dict(T.FOLDERS)
        self.addCleanup(lambda: (T.FOLDERS.clear(), T.FOLDERS.update(saved)))
        for name in names:
            (self.dir / name).mkdir(parents=True)
        return T.set_folders(self.dir)

    def test_rom_tools_is_renamed_once(self):
        # before 1.6.0 the tools folder was rom-tools/: it's renamed to tools/, contents and all
        root = self._layout("emulators", "rom-tools/Igir/Linux")
        self.assertEqual(T.folder_of(root, "tool"), self.dir / "rom-tools")   # used until renamed
        msg = T.upgrade_layout(root)
        self.assertIn("Renamed the tools folder", msg)
        self.assertTrue((self.dir / "tools" / "Igir" / "Linux").is_dir())
        self.assertFalse((self.dir / "rom-tools").exists())
        self.assertEqual(T.folder_of(root, "tool"), self.dir / "tools")
        self.assertEqual(T.upgrade_layout(root), "")                           # nothing left to do

    def test_rom_tools_kept_when_it_cant_be_renamed(self):
        root = self._layout("emulators", "rom-tools/Igir")
        with mock.patch.object(Path, "rename", side_effect=PermissionError("in use")):
            msg = T.upgrade_layout(root)
        self.assertIn("Couldn't rename", msg)
        self.assertEqual(T.folder_of(root, "tool"), self.dir / "rom-tools")   # still found there

    def test_rom_tools_and_tools_both_there(self):
        root = self._layout("emulators", "rom-tools/Igir", "tools/Retool")
        self.assertIn("Both", T.upgrade_layout(root))
        self.assertEqual(T.folder_of(root, "tool"), self.dir / "tools")
        self.assertTrue((self.dir / "rom-tools" / "Igir").is_dir())             # left alone

    def test_tools_with_a_folder_of_their_own_are_left_alone(self):
        saved = dict(T.FOLDERS)
        self.addCleanup(lambda: (T.FOLDERS.clear(), T.FOLDERS.update(saved)))
        (self.dir / "rom-tools" / "Igir").mkdir(parents=True)
        own = self.dir / "elsewhere"
        root = T.set_folders(self.dir, {"tool": own})
        self.assertEqual(T.upgrade_layout(root), "")
        self.assertTrue((self.dir / "rom-tools").is_dir())
        self.assertEqual(T.folder_of(root, "tool"), own)


# Holds the lock in another program until its input is closed. Prints "held" once it has it.
HOLDER = """
import sys
sys.path.insert(0, sys.argv[1])
from emutracker import tracker as T
with T.COLLECTION_LOCK.hold(sys.argv[2]):
    print("held", flush=True)
    sys.stdin.read()
"""


class OneCopyAtATime(TempFolder):
    def other_program(self):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, str(PROJECT / "src"), str(self.dir)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.finish, p)
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p

    @staticmethod
    def finish(p):
        p.kill()
        p.wait(10)
        for pipe in (p.stdin, p.stdout):
            if pipe and not pipe.closed:
                pipe.close()

    def test_busy_while_another_program_works(self):
        p = self.other_program()
        with self.assertRaises(T.FolderBusy):
            with T.COLLECTION_LOCK.hold(self.dir):
                pass
        p.stdin.close()                           # the other program finishes...
        p.wait(10)
        with T.COLLECTION_LOCK.hold(self.dir):    # ...and we can start
            pass

    def test_a_crashed_program_leaves_no_lock(self):
        p = self.other_program()
        p.kill()
        p.wait(10)
        with T.COLLECTION_LOCK.hold(self.dir):
            pass

    def test_several_jobs_in_one_program_share_it(self):
        # the app runs a few downloads at once: all share the lock, and the last one lets go
        with T.COLLECTION_LOCK.hold(self.dir):
            with T.COLLECTION_LOCK.hold(self.dir):
                pass
            self.assertIsNotNone(T.COLLECTION_LOCK._file)       # the first job still holds it
        self.assertIsNone(T.COLLECTION_LOCK._file)
        p = self.other_program()                                 # now free for others
        p.stdin.close()
        p.wait(10)


if __name__ == "__main__":
    unittest.main()
