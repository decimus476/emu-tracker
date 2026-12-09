# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The command line, run for real as a separate program (emutracker.py), offline: it starts,
answers --help, lists every entry, and --list shows an empty collection.

Run from the project folder:  python3 -m unittest discover -s tests
"""
import _isolate  # noqa: F401  (first: throwaway settings folders)
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def run(*args, folder):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, str(PROJECT / "emutracker.py"), *args, "--dir", str(folder)],
                          capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_help(self):
        r = subprocess.run([sys.executable, str(PROJECT / "emutracker.py"), "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--explain", r.stdout)

    def test_list_keys(self):
        r = run("--offline", "--list-keys", folder=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        for key in ("dolphin", "lutris", "igir"):
            self.assertIn(key, r.stdout)

    def test_list_an_empty_collection(self):
        r = run("--offline", "--list", folder=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue((self.dir / "emulators" / "emulators.txt").is_file())

    def test_stops_when_a_folder_set_in_the_app_is_missing(self):
        # the app's own folder for launchers is on a drive that isn't connected: the command
        # line must not create it (on the system disk, under the empty mount point)
        config = self.dir / "config"
        (config / "emutracker").mkdir(parents=True)
        main, gone = self.dir / "Games", self.dir / "usb" / "Launchers"
        main.mkdir()
        (config / "emutracker" / "gui.json").write_text(
            json.dumps({"root": str(main), "launchers_folder": str(gone)}), encoding="utf-8")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", XDG_CONFIG_HOME=str(config),
                   XDG_CACHE_HOME=str(self.dir / "cache"))
        r = subprocess.run([sys.executable, str(PROJECT / "emutracker.py"), "--offline", "--list"],
                           capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("launchers folder", r.stderr)
        self.assertFalse(gone.exists())
        self.assertFalse((self.dir / "usb").exists())


if __name__ == "__main__":
    unittest.main()
