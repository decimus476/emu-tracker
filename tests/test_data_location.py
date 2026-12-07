# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Where the app keeps its data (Settings > App data): this computer by default, or a chosen
folder (e.g. with the collection on a drive or NAS), with the token and cache each on this
computer or with the data. The app and the command line both find their files through
app_dirs() / token_file(), so these decide where everything is read and written.

Run from the project folder:  python3 -m unittest discover -s tests
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from emutracker import tracker as T  # noqa: E402


class DataLocation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "config"          # this computer's settings folder
        self.home_cache = self.tmp / "cache"
        self.nas = self.tmp / "nas" / "app-data"   # a chosen data folder
        patches = [mock.patch.object(T, "default_app_dirs", return_value=(self.home, self.home_cache)),
                   mock.patch.object(T, "DATA_FALLBACK", False)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_default_is_this_computer(self):
        self.assertEqual(T.data_location(), T.DATA_DEFAULTS)
        self.assertEqual(T.app_dirs(), (self.home, self.home_cache))
        self.assertEqual(T.token_file(), self.home / T.TOKEN_FILE)
        self.assertFalse(T.token_kept_apart())
        self.assertIsNone(T.data_folder_missing())

    def test_data_folder_with_token_and_cache_on_this_computer(self):
        self.nas.mkdir(parents=True)
        T.save_data_location(self.nas)
        self.assertTrue((self.home / T.DATA_POINTER).is_file())   # the pointer stays on this computer
        self.assertEqual(T.app_dirs(), (self.nas, self.home_cache))
        self.assertEqual(T.token_file(), self.home / T.TOKEN_FILE)
        self.assertTrue(T.token_kept_apart())

    def test_everything_with_the_data(self):
        self.nas.mkdir(parents=True)
        T.save_data_location(self.nas, token="data", cache="data")
        self.assertEqual(T.app_dirs(), (self.nas, self.nas / "cache"))
        self.assertEqual(T.token_file(), self.nas / T.TOKEN_FILE)
        self.assertFalse(T.token_kept_apart())

    def test_missing_folder_and_fallback(self):
        T.save_data_location(self.nas, token="data", cache="data")      # the drive isn't connected
        self.assertEqual(T.data_folder_missing(), self.nas)
        with mock.patch.object(T, "DATA_FALLBACK", True):               # "use this computer's settings"
            self.assertEqual(T.app_dirs(), (self.home, self.home_cache))
            self.assertEqual(T.token_file(), self.home / T.TOKEN_FILE)
            self.assertFalse(T.token_kept_apart())

    def test_damaged_or_odd_pointer(self):
        self.home.mkdir(parents=True)
        pointer = self.home / T.DATA_POINTER
        pointer.write_text("{not json", encoding="utf-8")
        self.assertEqual(T.data_location(), T.DATA_DEFAULTS)
        pointer.write_text(json.dumps({"folder": 5, "token": "elsewhere", "cache": "data"}), encoding="utf-8")
        self.assertEqual(T.data_location(), dict(T.DATA_DEFAULTS, cache="data"))

    def test_the_app_settings_follow_the_data(self):
        # the CLI reads the app's download folder from gui.json, wherever it is
        self.nas.mkdir(parents=True)
        (self.nas / "gui.json").write_text(json.dumps({"root": str(self.tmp / "Games")}), encoding="utf-8")
        T.save_data_location(self.nas)
        self.assertEqual(T.app_download_folder(), self.tmp / "Games")

    def test_token_page_link(self):
        url = T.token_create_url()
        self.assertTrue(url.startswith("https://github.com/settings/personal-access-tokens/new?"))
        self.assertIn("expires_in=366", url)
        name = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))["name"]
        self.assertLessEqual(len(T.urllib.parse.unquote_plus(name)), 40)   # GitHub's limit


if __name__ == "__main__":
    unittest.main()
