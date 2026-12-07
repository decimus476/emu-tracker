# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The desktop app, driven without a screen (Qt's "offscreen" platform) and without the
network: start-up, Settings (App data, Create token), Backup, your own icons, where icons come
from, and a download with a made-up release whose file is "downloaded" by a fake. Message boxes
are answered by the test (ANSWER), restarts are recorded instead of done.

Skipped where PySide6 isn't installed. Run from the project folder:
    python3 -m unittest discover -s tests          (on NixOS: nix develop -c ...)
"""
import _isolate  # noqa: F401  (first: throwaway settings folders)
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor, QFont, QImage
    from PySide6.QtWidgets import QApplication, QLabel, QMenu, QMessageBox, QPushButton
    from emutracker import gui as G
    from emutracker import tracker as T
    HAVE_QT = True
except ImportError:                     # PySide6 not installed: the class below is skipped
    HAVE_QT = False

ANSWER = []                             # the button text the next message box gets "clicked"
SHOWN = []                              # texts of information / warning boxes
MENUS = []                              # actions of each context menu opened


def offline(*_a, **_k):
    raise OSError("no network in tests")


class Ignore:
    """Stands in for a closed window's thread pools: work handed to it is dropped."""
    def submit(self, *_a, **_k):
        return None

    def shutdown(self, *_a, **_k):
        return None


def small_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("emu.exe", b"not really an emulator")
    return buf.getvalue()


@unittest.skipUnless(HAVE_QT, "PySide6 isn't installed")
class Gui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        G.apply_theme("snes")
        cls.head, body = G.pick_font()
        cls.app.setStyleSheet(G.stylesheet(cls.head, body))

        class TestMenu(QMenu):
            def exec(self, *_a):
                MENUS.append([a.text() for a in self.actions()])
        patches = [mock.patch.object(T, "get_json", offline), mock.patch.object(T, "get_text", offline),
                   mock.patch.object(T, "http_open", offline), mock.patch.object(G, "_get", offline),
                   mock.patch.object(QMessageBox, "exec", lambda box: setattr(
                       box, "_pick", next((b for b in box.buttons() if ANSWER and b.text() == ANSWER[0]), None))),
                   mock.patch.object(QMessageBox, "clickedButton", lambda box: getattr(box, "_pick", None)),
                   mock.patch.object(QMessageBox, "information", staticmethod(lambda *a, **k: SHOWN.append(a[2]))),
                   mock.patch.object(QMessageBox, "warning", staticmethod(lambda *a, **k: SHOWN.append(a[2]))),
                   mock.patch.object(QMessageBox, "question",
                                     staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)),
                   mock.patch("PySide6.QtWidgets.QMenu", TestMenu)]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "Games").mkdir()
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp / "cfg"),
                                           "XDG_CACHE_HOME": str(self.tmp / "cache")})
        env.start()
        self.addCleanup(env.stop)
        fallback = mock.patch.object(T, "DATA_FALLBACK", False)
        fallback.start()
        self.addCleanup(fallback.stop)
        self.addCleanup(G.set_data_dirs)            # back to the throwaway folders after the test
        G.set_data_dirs()
        ANSWER.clear()
        SHOWN.clear()
        MENUS.clear()
        self.home = T.default_app_dirs()[0]

    def pump(self, seconds=0.3):
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def window(self):
        out = sys.stdout
        w = G.MainWindow(QFont(self.head))
        w.restarted = False
        w.restart_app = lambda: setattr(w, "restarted", True)
        w.set_root(str(self.tmp / "Games"))

        def close():
            w.hide()
            for name in ("fetch_pool", "job_pool", "icon_pool"):
                getattr(w.worker, name).shutdown(wait=True, cancel_futures=True)
                setattr(w.worker, name, Ignore())     # timers firing later find nothing to start
            sys.stdout = out
        self.addCleanup(close)
        self.pump(0.1)
        return w

    def restart(self):
        """What a restart does: read the folders again, open a new window."""
        G.set_data_dirs()
        return self.window()

    # ------------------------------------------------------------------ start-up
    def test_tabs_and_settings(self):
        w = self.window()
        self.assertEqual([w.tabs.tabText(i) for i in range(w.tabs.count())],
                         ["Emulators", "Launchers", "Tools", "Settings"])
        labels = {lab.text() for lab in w.settings_page.findChildren(QLabel)}
        for section in ("DOWNLOAD LOCATION", "GITHUB API TOKEN", "BACKUP", "APP DATA", "ABOUT"):
            self.assertIn(section, labels)
        buttons = {b.text() for b in w.settings_page.findChildren(QPushButton)}
        self.assertIn("Create token", buttons)
        self.assertTrue(T.token_create_url().startswith("https://github.com/settings/personal-access-tokens/new?"))

    # ------------------------------------------------------------------ App data
    def test_app_data_moves_and_comes_back(self):
        nas = self.tmp / "nas"
        w = self.window()
        w.set_token("github_pat_TEST")
        w.cfg["favorites"] = ["emulator:dolphin"]
        w.cfg.save()
        w.change_data_location(str(nas), "computer", "computer")
        self.assertTrue(w.restarted)
        saved = json.loads((nas / "gui.json").read_text())
        self.assertEqual(saved["favorites"], ["emulator:dolphin"])
        self.assertNotIn("token", saved)                        # the token stays on this computer
        self.assertIn("github_pat_TEST", (self.home / T.TOKEN_FILE).read_text())

        w = self.restart()
        self.assertEqual(G.CONFIG_FILE, nas / "gui.json")
        self.assertEqual(w.cfg["token"], "github_pat_TEST")      # found in this computer's file

        ANSWER[:] = ["Keep it on this computer"]                # the warning: say no
        w.change_data_location(str(nas), "data", "data")
        self.assertEqual(T.data_location()["token"], "computer")
        ANSWER[:] = ["Move it anyway"]
        w.change_data_location(str(nas), "data", "data")
        self.assertIn("github_pat_TEST", (nas / T.TOKEN_FILE).read_text())

        w = self.restart()
        ANSWER[:] = ["Replace them"]                            # this computer has old settings
        w.change_data_location("", "data", "data")
        self.assertEqual(T.data_location(), T.DATA_DEFAULTS)
        self.assertFalse((nas / T.TOKEN_FILE).exists())        # not left on the drive

    def test_missing_data_folder(self):
        T.save_data_location(self.tmp / "unplugged")
        ANSWER[:] = ["Quit"]
        self.assertFalse(G.check_data_folder())
        ANSWER[:] = ["Use this computer's settings"]
        self.assertTrue(G.check_data_folder())
        self.assertTrue(T.DATA_FALLBACK)
        self.assertEqual(G.CONFIG_DIR, self.home)

    # ------------------------------------------------------------------ Backup
    def test_export_and_import(self):
        w = self.window()
        w.set_token("github_pat_TEST")
        w.cfg["favorites"] = ["emulator:mame"]
        backup = self.tmp / "backup.json"
        with mock.patch.object(G, "pick_json_file", lambda *a, **k: str(backup)):
            w.settings_page.export_token.setChecked(True)
            w.export_settings()
            data = json.loads(backup.read_text())
            self.assertEqual((data["app"], data["github_token"]), (G.APP_ID, "github_pat_TEST"))
            w.cfg["favorites"] = []
            w.set_token("")
            w.import_settings()
        self.assertEqual(w.cfg["favorites"], ["emulator:mame"])
        self.assertEqual(w.cfg["token"], "github_pat_TEST")

    def test_import_backup_from_before_the_rename(self):
        w = self.window()
        backup = self.tmp / "old.json"
        backup.write_text(json.dumps({"app": "emu-tracker", "format": 1,
                                      "settings": {"favorites": ["emulator:stella"]}}))
        with mock.patch.object(G, "pick_json_file", lambda *a, **k: str(backup)):
            w.import_settings()
        self.assertEqual(w.cfg["favorites"], ["emulator:stella"])

    # ------------------------------------------------------------------ icons
    def test_icons_never_from_owner_pictures(self):
        tables = {**T.EMULATORS, **T.LAUNCHERS, **T.TOOLS}
        for key, cfg in tables.items():
            for url in G.Worker._icon_urls(cfg):
                if isinstance(url, str):
                    with self.subTest(key=key):
                        self.assertFalse(url.startswith("https://github.com/") and url.endswith(".png?size=96"))

    def test_own_icon(self):
        w = self.window()
        card = w.card("emulator:ruffle")
        card.icon_menu(QPoint(0, 0))
        self.assertEqual(MENUS[-1], ["Use my own icon..."])

        wide = QImage(300, 150, QImage.Format_ARGB32)
        wide.fill(QColor("blue"))
        wide.save(str(self.tmp / "wide.png"))
        ANSWER[:] = ["Choose image..."]
        with mock.patch.object(G, "pick_file", lambda *a, **k: str(self.tmp / "wide.png")):
            w.set_own_icon(card.entry)
        saved = QImage(str(G.own_icon_path(card.entry)))
        self.assertEqual((saved.width(), saved.height()), (256, 256))
        self.assertEqual(saved.pixelColor(5, 5).alpha(), 0)          # transparent edges
        self.assertTrue(card.real_icon)
        card.icon_menu(QPoint(0, 0))
        self.assertEqual(MENUS[-1], ["Use my own icon...", "Remove my own icon"])

        (self.tmp / "not-an-image.png").write_text("hello")
        with mock.patch.object(G, "pick_file", lambda *a, **k: str(self.tmp / "not-an-image.png")):
            w.set_own_icon(card.entry)
        self.assertTrue(any("Couldn't use" in s for s in SHOWN))
        self.assertEqual(QImage(str(G.own_icon_path(card.entry))).width(), 256)   # kept

        w.remove_own_icon(card.entry)
        self.assertFalse(G.own_icon_path(card.entry).exists())
        self.assertFalse(card.real_icon)

    # ------------------------------------------------------------------ a download
    def test_download_with_a_faked_file(self):
        w = self.window()
        entry = w.card("emulator:gearboy").entry
        data = small_zip()
        rel = T.Release("9.9.9", "test-key", [T.Asset("gearboy-9.9.9-windows-x64.zip",
                                                       "https://example.org/gearboy.zip", "Windows",
                                                       len(data))], date="2026-12-01")
        w.store.put(entry.id, False, rel, "")

        def fake_download(asset, dest_dir, progress):
            part = Path(dest_dir) / (asset.name + ".part")
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(data)
            return part, hashlib.sha256(data).hexdigest()

        states = []
        w.bridge.job_state.connect(lambda _job, state, detail: states.append(state) or (detail and print("JOB", state, detail)))
        with mock.patch.object(T, "download_part", fake_download):
            w.worker.enqueue(entry, False, {"gearboy-9.9.9-windows-x64.zip"}, "test")
            deadline = time.time() + 20
            while time.time() < deadline and not set(states) - {"queued", "running"}:
                self.pump(0.1)
        self.assertNotIn("failed", states, states)
        files = list(entry.base(w.cfg.root).rglob("gearboy-9.9.9-windows-x64.zip"))
        self.assertEqual(len(files), 1, states)
        self.assertEqual(files[0].parent.name, "Windows")
        manifest = json.loads((entry.folder(w.cfg.root) / "manifest.json").read_text())
        self.assertIn("9.9.9", json.dumps(manifest))


if __name__ == "__main__":
    unittest.main()
