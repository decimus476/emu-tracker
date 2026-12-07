# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""CustomDialog: + Custom (your own emulator, launcher or tool)."""
from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QStackedWidget, QTableWidget, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# Add a custom emulator, launcher or tool
# --------------------------------------------------------------------------
class CustomDialog(QDialog):
    """"+ Custom": add your own emulator, launcher or tool (kind "emulator" / "launcher" /
    "tool"), either from a GitHub repository or from direct download links (each with its
    operating system). The result is in result_cfg."""
    def __init__(self, parent, kind="emulator"):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(f"Add a custom {T.CUSTOM_WHAT[kind]}")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText({"emulator": "e.g. Lime3DS", "launcher": "e.g. Pegasus",
                                      "tool": "e.g. RomM"}[kind])
        # emulators list the systems they play; launchers and tools say what they do
        self.systems = QLineEdit()
        if kind == "emulator":
            self.systems.setPlaceholderText("optional, comma separated: Nintendo 3DS, ...")
        else:
            self.systems.setPlaceholderText("optional, one line: what it does")
        form.addRow("Name:", self.name)
        form.addRow("Systems:" if kind == "emulator" else "About:", self.systems)
        lay.addLayout(form)

        kind = QHBoxLayout()
        self.gh = QRadioButton("GitHub repository")
        self.links = QRadioButton("Direct download link(s)")
        self.gh.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.gh)
        grp.addButton(self.links)
        kind.addWidget(self.gh)
        kind.addWidget(self.links)
        kind.addStretch()
        lay.addLayout(kind)

        self.stack = QStackedWidget()
        gh_page = QWidget()
        g = QFormLayout(gh_page)
        g.setContentsMargins(0, 6, 0, 0)
        self.repo = QLineEdit()
        self.repo.setPlaceholderText("owner/repo  or  https://github.com/owner/repo")
        g.addRow("Repository:", self.repo)
        hint = QLabel("The latest release's files are listed by OS, like the built-in ones.")
        hint.setObjectName("muted")
        g.addRow("", hint)
        self.stack.addWidget(gh_page)

        link_page = QWidget()
        lv = QVBoxLayout(link_page)
        lv.setContentsMargins(0, 6, 0, 0)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Download URL", "OS"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(150)
        lv.addWidget(self.table)
        btns = QHBoxLayout()
        add = _theme.flat(QPushButton("+ Add link"))
        add.clicked.connect(self.add_row)
        rm = _theme.flat(QPushButton("− Remove selected"))
        rm.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        self.version = QLineEdit()
        self.version.setPlaceholderText("version label (optional)")
        btns.addWidget(add)
        btns.addWidget(rm)
        btns.addStretch()
        btns.addWidget(self.version)
        lv.addLayout(btns)
        self.add_row()
        self.stack.addWidget(link_page)
        lay.addWidget(self.stack)
        self.gh.toggled.connect(lambda on: self.stack.setCurrentIndex(0 if on else 1))

        self.error = QLabel("")
        self.error.setStyleSheet(f"color:{_theme.C['red']}; font-weight:bold;")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _theme.face(bb.button(QDialogButtonBox.Ok), "a").setText("Add")
        bb.accepted.connect(self.validate)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_cfg = None

    def add_row(self):
        r = self.table.rowCount()
        self.table.insertRow(r)
        combo = QComboBox()
        combo.addItems(["Auto-detect"] + T.ALL_OSES)
        self.table.setCellWidget(r, 1, combo)

    def validate(self):
        """Check what was entered; show what's wrong, or build result_cfg and close the dialog."""
        name = self.name.text().strip()
        problem = T.name_problem(name)
        if problem:
            self.error.setText(problem[0].upper() + problem[1:] + ".")
            return
        # emulators: "systems" (a list); launchers / tools: "about" (one line)
        if self.kind == "emulator":
            described = {"systems": [s.strip() for s in self.systems.text().split(",") if s.strip()]}
        else:
            described = {"about": self.systems.text().strip()}
        if self.gh.isChecked():
            repo = T.github_repo(self.repo.text())
            if not repo:
                self.error.setText("Enter the repository as owner/repo or its GitHub link.")
                return
            self.result_cfg = {"name": name, "source": "github", "repo": repo, **described}
        else:
            urls = []
            for r in range(self.table.rowCount()):
                item = self.table.item(r, 0)
                url = item.text().strip() if item else ""
                if not url:
                    continue
                if not re.match(r"https?://", url):
                    self.error.setText(f"Not a web link: {url}")
                    return
                os_name = self.table.cellWidget(r, 1).currentText()
                if os_name == "Auto-detect":
                    os_name = T.detect_os(urllib.parse.unquote(url.split("?")[0].rsplit("/", 1)[-1]))
                    if not os_name:
                        self.error.setText(f"Can't tell which OS this is for - pick one: {url}")
                        return
                urls.append({"url": url, "os": os_name})
            if not urls:
                self.error.setText("Add at least one download link.")
                return
            self.result_cfg = {"name": name, "source": "static", "urls": urls, **described}
            if self.version.text().strip():
                self.result_cfg["version"] = self.version.text().strip()
        self.accept()


from . import theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
