# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""SettingsPage: the Settings tab."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox,
                               QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import __version__  # noqa: E402
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# Settings page
# --------------------------------------------------------------------------
class SettingsPage(QWidget):
    """The Settings tab: download location, GitHub token, lists, downloads, appearance, backup,
    app data and about (what you follow and download is on the Follow tab). Most choices are saved as soon as they change
    (through MainWindow.set_option)."""
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        cfg = app.cfg
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("listInner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        def section(title, help_text=""):
            """A titled box on the Settings page (with optional help text); returns its layout."""
            box = QFrame()
            box.setObjectName("section")
            v = QVBoxLayout(box)
            v.setContentsMargins(16, 12, 16, 14)
            h = QLabel(title)
            h.setObjectName("h2")
            v.addWidget(h)
            if help_text:
                t = QLabel(help_text)
                t.setObjectName("muted")
                t.setWordWrap(True)
                t.setOpenExternalLinks(True)
                v.addWidget(t)
            lay.addWidget(box)
            return v

        # download location
        v = section("DOWNLOAD LOCATION",
                    f"The main folder. Everything is saved in it, in three folders: {T.EMULATORS_DIR}, "
                    f"{T.LAUNCHERS_DIR} and {T.TOOLS_DIR}, with one folder inside for each program. "
                    "The layout is the same as emutracker.py uses, so the command-line script can share "
                    "it. The emulators, launchers and tools can each have a folder of their own "
                    "instead, e.g. on another drive; leave a row empty to use the main folder.")
        row = QHBoxLayout()
        self.root_edit = QLineEdit(cfg["root"])
        self.root_edit.setPlaceholderText("Not set - you'll be asked on your first download")
        self.root_edit.editingFinished.connect(lambda: self.app.set_root(self.root_edit.text().strip()))
        browse = _theme.face(QPushButton("Browse..."), "blue")
        browse.clicked.connect(self.browse)
        row.addWidget(self.root_edit, 1)
        row.addWidget(browse)
        v.addLayout(row)
        # a folder of their own for the emulators, launchers and tools (empty = the default,
        # a folder of their own inside the main folder above)
        self.own_edits = {}
        for kind, key in T.FOLDER_SETTINGS.items():
            row = QHBoxLayout()
            lab = QLabel(f"{_config.FOLDER_TITLES[kind]}:")
            lab.setMinimumWidth(130)
            edit = QLineEdit(cfg.get(key, ""))
            edit.editingFinished.connect(lambda k=kind, e=edit: self.app.set_own_folder(k, e.text().strip()))
            pick = _theme.face(QPushButton("Browse..."), "blue")
            pick.clicked.connect(lambda _=False, k=kind: self.browse_own(k))
            reset = QPushButton("Default")
            reset.setToolTip(f"Use the {_config.FOLDER_DIRS[kind]} folder inside the main download folder again")
            reset.clicked.connect(lambda _=False, k=kind: self.app.set_own_folder(k, ""))
            row.addWidget(lab)
            row.addWidget(edit, 1)
            row.addWidget(pick)
            row.addWidget(reset)
            v.addLayout(row)
            self.own_edits[kind] = edit
        self.update_folder_hints()

        # token
        v = section("GITHUB API TOKEN",
                    "Optional, but recommended: without one GitHub allows 60 checks an hour, with "
                    "one 5,000. Create token opens GitHub's page for a new token, already filled in "
                    "(public repositories, read-only, no permissions): sign in, press Generate token "
                    "and paste it here.")
        row = QHBoxLayout()
        self.token_edit = QLineEdit(cfg["token"])
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("github_pat_...")
        self.token_edit.editingFinished.connect(self.save_token)
        show = QCheckBox("Show")
        show.toggled.connect(lambda on: self.token_edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        test = _theme.face(QPushButton("Test"), "green")
        test.clicked.connect(self.test_token)
        create = _theme.face(QPushButton("Create token"), "blue")
        create.setToolTip("Opens github.com in your web browser")
        create.clicked.connect(lambda: _dialogs.open_url(QUrl(T.token_create_url())))
        row.addWidget(self.token_edit, 1)
        row.addWidget(show)
        row.addWidget(test)
        row.addWidget(create)
        v.addLayout(row)
        self.token_msg = QLabel("")
        self.token_msg.setWordWrap(True)
        v.addWidget(self.token_msg)

        # what's listed (the systems are chosen on the Follow tab)
        v = section("LISTS", "Which systems' files are listed and downloaded is chosen on the Follow tab.")
        self.extras = QCheckBox("Also list extra files (source code, debug symbols, checksums, servers...)")
        self.extras.setChecked(bool(cfg["show_extras"]))
        self.extras.toggled.connect(lambda on: self.app.set_option("show_extras", on))
        v.addWidget(self.extras)

        # performance
        v = section("DOWNLOADS")
        form = QFormLayout()
        self.jobs = QSpinBox()
        self.jobs.setRange(1, 8)
        self.jobs.setFixedWidth(110)
        self.jobs.setValue(int(cfg["jobs"]))
        self.jobs.valueChanged.connect(lambda n: self.app.set_option("jobs", n))
        form.addRow("Files downloaded at the same time (per emulator):", self.jobs)
        v.addLayout(form)
        self.unpack = QCheckBox("Unpack downloads (.zip, .7z, .tar) into a ready-to-run folder next to each file")
        self.unpack.setToolTip("The downloaded archive is kept. When a new version arrives, the old\n"
                               "unpacked folder is archived (or deleted) along with the old file.")
        self.unpack.setChecked(bool(T.SETTINGS["unpack"]))
        self.unpack.toggled.connect(self.app.set_unpack)
        v.addWidget(self.unpack)
        sel_note = QLabel("")
        sel_note.setObjectName("muted")
        sel_note.setWordWrap(True)
        self.sel_note = sel_note
        v.addWidget(sel_note)

        # appearance
        v = section("APPEARANCE", "Colours inspired by classic consoles.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme:"))
        self.theme = QComboBox()
        for key, (name, _) in _theme.THEMES.items():
            self.theme.addItem(name + (" (default)" if key == _theme.DEFAULT_THEME else ""), key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(_theme.CURRENT_THEME)))
        self.theme.setFixedWidth(260)
        row.addWidget(self.theme)
        row.addStretch()
        v.addLayout(row)
        self.theme.currentIndexChanged.connect(lambda i: self.app.switch_theme(self.theme.itemData(i)))

        # backup
        v = section("BACKUP", "Save your settings, what you follow and custom entries to a "
                              "file, e.g. to set up another computer the same way.")
        row = QHBoxLayout()
        exp = _theme.face(QPushButton("Export..."), "blue")
        exp.clicked.connect(self.app.export_settings)
        imp = _theme.face(QPushButton("Import..."), "green")
        imp.clicked.connect(self.app.import_settings)
        self.export_token = QCheckBox("Include the GitHub token (keep that file private)")
        row.addWidget(exp)
        row.addWidget(imp)
        row.addWidget(self.export_token)
        row.addStretch()
        v.addLayout(row)

        # app data
        v = section("APP DATA",
                    "Where Emu Tracker keeps its settings, what you follow and your own icons. "
                    "Keep them with your collection, e.g. on an external drive or NAS, and another "
                    "computer can use the same setup: choose the same folder here on that computer. "
                    "(Your downloads go where Download location says.)")
        loc = T.data_location()
        row = QHBoxLayout()
        self.data_edit = QLineEdit(loc["folder"])
        self.data_edit.setReadOnly(True)
        self.data_edit.setPlaceholderText(f"This computer: {T.default_app_dirs()[0]}")
        data_browse = _theme.face(QPushButton("Browse..."), "blue")
        data_browse.clicked.connect(self.browse_data)
        with_coll = QPushButton("With my collection")
        with_coll.setToolTip(f"The {T.DATA_IN_COLLECTION} folder inside your main download folder")
        with_coll.clicked.connect(self.data_with_collection)
        here = QPushButton("This computer")
        here.setToolTip("The usual place on this computer (the default)")
        here.clicked.connect(lambda: self.set_data_choice(""))
        row.addWidget(self.data_edit, 1)
        row.addWidget(data_browse)
        row.addWidget(with_coll)
        row.addWidget(here)
        v.addLayout(row)
        form = QFormLayout()
        self.data_token = QComboBox()
        self.data_token.addItem("On this computer (recommended)", "computer")
        self.data_token.addItem("With the app data", "data")
        self.data_token.setCurrentIndex(max(0, self.data_token.findData(loc["token"])))
        self.data_token.setFixedWidth(300)
        self.data_cache = QComboBox()
        self.data_cache.addItem("On this computer", "computer")
        self.data_cache.addItem("With the app data", "data")
        self.data_cache.setCurrentIndex(max(0, self.data_cache.findData(loc["cache"])))
        self.data_cache.setFixedWidth(300)
        self.data_cache.setToolTip("Release information and icons. They can always be downloaded again;\n"
                                   "on this computer they load faster than from a network share.")
        form.addRow("GitHub token:", self.data_token)
        form.addRow("Cache (release info, icons):", self.data_cache)
        v.addLayout(form)
        row = QHBoxLayout()
        apply_data = _theme.face(QPushButton("Apply and restart"), "green")
        apply_data.clicked.connect(lambda: self.app.change_data_location(
            self.data_edit.text().strip(), self.data_token.currentData(), self.data_cache.currentData()))
        row.addWidget(apply_data)
        self.data_msg = QLabel("")
        self.data_msg.setWordWrap(True)
        row.addWidget(self.data_msg, 1)
        v.addLayout(row)
        self.set_data_choice(loc["folder"])
        if T.DATA_FALLBACK:
            self.data_msg.setText(f"{loc['folder']} isn't there, so this computer's settings are used this "
                                  f"time. Connect the drive and restart, or choose This computer to stop using it.")
            self.data_msg.setStyleSheet(f"color:{_theme.C['red']}; font-weight:bold;")

        # about
        v = section("ABOUT")
        about = QLabel(
            f"<b>{_base.APP_NAME} {__version__}</b>: downloads the newest releases of emulators, launchers and "
            f"tools from their official release pages. It collects the download files; it doesn't "
            f"install or update the programs themselves.<br>"
            f"Emulators, launchers and tools are third-party software under their own licences; this "
            f"tool is not affiliated with any of them.<br>"
            f"Free software under the GNU General Public License, version 3 or later. "
            f"It comes with no warranty.<br>"
            f"Built with Qt / PySide6 (LGPL-3.0). Title font: Russo One (SIL Open Font License).<br><br>"
            f"Settings: {_card._esc(str(_config.CONFIG_DIR))}<br>Cache: {_card._esc(str(_config.CACHE_DIR))}")
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(about)
        trivia = QCheckBox("Show retro gaming trivia in the title bar (changes every 10 seconds; click it for the next one)")
        trivia.setChecked(bool(cfg.get("show_trivia", True)))
        trivia.toggled.connect(lambda on: self.app.set_option("show_trivia", on))
        v.addWidget(trivia)
        row = QHBoxLayout()
        self.update_check = _theme.flat(QPushButton("Check for app updates"))
        self.update_check.clicked.connect(lambda: self.app.check_remote(manual=True))
        self.update_msg = QLabel("")
        self.update_msg.setWordWrap(True)
        self.update_msg.setOpenExternalLinks(True)
        if not _config.app_repo():
            self.update_check.setEnabled(False)
            self.update_msg.setText("Update checks and emulator-list updates start once the project is "
                                    "published on GitHub (APP_REPO in src/emutracker/thispc.py).")
            self.update_msg.setObjectName("muted")
        self.notes_btn = _theme.flat(QPushButton("Release notes"))
        self.notes_btn.setToolTip(f"What's new in Emu Tracker {__version__}")
        self.notes_btn.clicked.connect(self.app.show_app_notes)
        if not _config.app_repo():
            self.notes_btn.setEnabled(False)
        row.addWidget(self.update_check)
        row.addWidget(self.notes_btn)
        row.addWidget(self.update_msg, 1)
        v.addLayout(row)
        lay.addStretch()
        self.update_sel_note()

    def update_sel_note(self):
        root = self.app.cfg.root
        if root and (root / T.SELECTION_FILE).exists():
            self.sel_note.setText(f"Folder layout, unpacking and extra-file choices come from "
                                  f"{root / T.SELECTION_FILE} (change them with emutracker.py --select).")
        else:
            self.sel_note.setText("Files are saved in OS folders, e.g. Dolphin/Windows/...")

    def browse(self):
        d = _dialogs.pick_directory(self, "Choose the download folder", self.root_edit.text() or str(Path.home()))
        if d:
            self.root_edit.setText(d)
            self.app.set_root(d)

    def browse_own(self, kind):
        """Browse... next to the emulators / launchers / tools folder."""
        start = self.own_edits[kind].text() or self.root_edit.text() or str(Path.home())
        d = _dialogs.pick_directory(self, f"Choose the folder for the {_config.FOLDER_WHAT[kind]}", start)
        if d:
            self.app.set_own_folder(kind, d)

    def update_folder_hints(self):
        """Show in each empty folder row where its default is, under the main folder."""
        master = T.FOLDERS.get("master") or self.app.cfg.chosen
        for kind, edit in self.own_edits.items():
            edit.setPlaceholderText(f"Default: {Path(master) / _config.FOLDER_DIRS[kind]}" if master else
                                    f"Default: <main folder>/{_config.FOLDER_DIRS[kind]}")

    def save_token(self):
        self.app.set_token(self.token_edit.text().strip())

    def set_data_choice(self, folder):
        """Show a data folder choice ("" = this computer); nothing moves until Apply and restart."""
        self.data_edit.setText(folder)
        for combo in (self.data_token, self.data_cache):
            combo.setEnabled(bool(folder))       # with the data on this computer, so are they
            if not folder:
                combo.setCurrentIndex(0)

    def browse_data(self):
        d = _dialogs.pick_directory(self, "Choose a folder for Emu Tracker's data",
                           self.data_edit.text() or str(self.app.cfg.chosen or Path.home()))
        if d:
            self.set_data_choice(d)

    def data_with_collection(self):
        chosen = self.app.cfg.chosen
        if not chosen:
            QMessageBox.information(self, _base.APP_NAME, "Choose a download location first (Download location above).")
            return
        self.set_data_choice(str(chosen / T.DATA_IN_COLLECTION))

    def test_token(self):
        self.save_token()
        if not self.app.cfg["token"]:
            self.token_msg.setText("No token entered.")
            return
        self.token_msg.setText("Asking GitHub...")
        self.app.worker.check_token()

    def token_result(self, ok, msg):
        self._token_ok = ok
        color = _theme.C["green"] if ok else (_theme.C["red"] if ok is False else _theme.C["edge"])
        self.token_msg.setText(msg)
        self.token_msg.setStyleSheet(f"color:{color}; font-weight:bold;")

    def recolor(self):
        if hasattr(self, "_token_ok"):
            self.token_result(self._token_ok, self.token_msg.text())


from . import base as _base, card as _card, config as _config, dialogs as _dialogs, theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
