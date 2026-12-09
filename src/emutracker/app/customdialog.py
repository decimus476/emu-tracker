# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""CustomDialog: + Custom (your own emulator, launcher or tool)."""
from __future__ import annotations

import re
import threading
import urllib.parse
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QStackedWidget, QTableWidget, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# The checks behind Add (they use the network: run in a thread)
# --------------------------------------------------------------------------
def check_project(text):
    """A pasted project link -> ({"source": ..., ...}, "") once its latest release has been read,
    or (None, what's wrong). When the project was recognised but its releases couldn't be read
    (offline, GitHub's hourly limit, no release yet): (its source, what's wrong) - it may still
    be added."""
    if not text.strip():
        return None, "Paste the project's link."
    try:
        what, found = T.identify_link(text)
    except ValueError as e:
        return None, _sentence(str(e))
    if what == "file":
        return None, ("That's a link to a file, not a project page. Choose Direct download link(s) "
                      "for it, or paste the project's page.")
    problem = T.source_problem(found)
    if problem:
        return None, _sentence(problem)
    try:
        rel = T.fetch_release(dict(found, name="check"), False)
    except Exception as e:
        return found, _sentence(f"couldn't read the releases there: {e}")
    if rel is None or not rel.assets:
        return found, "Found the project, but its latest release has no files to download."
    return found, ""


def check_links(rows):
    """[(url, chosen OS or "Auto-detect")] -> ([{"url", "os"}], "") or (None, what's wrong).
    Each link must be a file: a project page or an ordinary web page is refused."""
    urls = []
    for url, os_name in rows:
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            return None, f"Not a web link: {url}"
        try:
            what, _found = T.identify_link(url, ask=False)
        except ValueError as e:
            return None, _sentence(str(e))
        if what == "project":
            return None, (f"{url} is a project page: choose Project link for it, so new releases "
                          f"are found automatically.")
        if os_name == "Auto-detect":
            os_name = T.detect_os(urllib.parse.unquote(url.split("?")[0].rsplit("/", 1)[-1]))
            if not os_name:
                return None, f"Can't tell which OS this is for - pick one: {url}"
        urls.append({"url": url, "os": os_name})
    if not urls:
        return None, "Add at least one download link."
    return urls, ""


def _sentence(text):
    text = text.strip()
    if not re.match(r"https?://", text):        # a web address stays as it is
        text = text[:1].upper() + text[1:]
    return text + ("" if text.endswith((".", "!", "?")) else ".")


class _Checked(QObject):
    """Brings a check's answer from its thread back to the window."""
    done = Signal(object, str)


# --------------------------------------------------------------------------
# Add a custom emulator, launcher or tool
# --------------------------------------------------------------------------
class CustomDialog(QDialog):
    """"+ Custom": add your own emulator, launcher or tool (kind "emulator" / "launcher" /
    "tool"), either from a project link (GitHub, GitLab, Codeberg / Forgejo / Gitea,
    SourceForge: new releases are found automatically) or from direct download links (each
    with its operating system). Add checks the source first, in the background. The result is
    in result_cfg."""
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
        self.gh = QRadioButton("Project link")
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
        self.repo.setPlaceholderText("https://github.com/owner/repo  ·  gitlab.com/...  ·  codeberg.org/...")
        g.addRow("Link:", self.repo)
        hint = QLabel("A project on GitHub, GitLab, Codeberg / Forgejo / Gitea (also self-hosted) or "
                      "SourceForge. New releases are found automatically, and their files are listed "
                      "by OS like the built-in ones.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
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
        link_hint = QLabel("Links to the files themselves. A new version is found only if the file at "
                           "the same link changes.")
        link_hint.setObjectName("muted")
        link_hint.setWordWrap(True)
        lv.addWidget(link_hint)
        self.add_row()
        self.stack.addWidget(link_page)
        lay.addWidget(self.stack)
        self.gh.toggled.connect(lambda on: self.stack.setCurrentIndex(0 if on else 1))

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color:{_theme.C['red']}; font-weight:bold;")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.add_button = _theme.face(bb.button(QDialogButtonBox.Ok), "red")
        self.add_button.setText("Add")
        bb.accepted.connect(self.validate)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_cfg = None
        self.pending = None                      # what's being checked: (name, described, ...)
        self.anyway = None                       # (link, source) that may be added unchecked
        self.checked = _Checked()
        self.checked.done.connect(self.check_done)

    def add_row(self):
        r = self.table.rowCount()
        self.table.insertRow(r)
        combo = QComboBox()
        combo.addItems(["Auto-detect"] + T.ALL_OSES)
        self.table.setCellWidget(r, 1, combo)

    def validate(self):
        """Check what was entered; show what's wrong, or check the source in the background
        (check_done then builds result_cfg and closes the window)."""
        if self.pending:
            return                               # already checking
        name = self.name.text().strip()
        anyway, self.anyway = self.anyway, None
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
            text = self.repo.text()
            if anyway and anyway[0] == text:     # "Press Add again to add it anyway"
                self.result_cfg = {"name": name, **anyway[1], **described}
                self.accept()
                return
            job = lambda: check_project(text)
        else:
            rows = []
            for r in range(self.table.rowCount()):
                item = self.table.item(r, 0)
                url = item.text().strip() if item else ""
                if url:
                    rows.append((url, self.table.cellWidget(r, 1).currentText()))
            if not rows:
                self.error.setText("Add at least one download link.")
                return
            job = lambda: check_links(rows)
        self.pending = (name, described, self.gh.isChecked(), self.repo.text())
        self.add_button.setEnabled(False)
        self.error.setText("Checking...")
        self.error.setStyleSheet(f"color:{_theme.C['muted']};")

        def run():
            try:
                found, problem = job()
            except Exception as e:               # never leave the window waiting
                found, problem = None, _sentence(f"the check failed: {e}")
            self.checked.done.emit(found, problem)
        threading.Thread(target=run, daemon=True).start()

    def check_done(self, found, problem):
        name, described, project, text = self.pending
        self.pending = None
        self.add_button.setEnabled(True)
        self.error.setStyleSheet(f"color:{_theme.C['red']}; font-weight:bold;")
        if not self.isVisible():                 # closed while checking
            return
        if problem:
            if project and found:                # recognised, but its releases couldn't be read
                self.anyway = (text, found)
                problem += " Press Add again to add it anyway."
            self.error.setText(problem)
            return
        if project:
            self.result_cfg = {"name": name, **found, **described}
        else:
            self.result_cfg = {"name": name, "source": "static", "urls": found, **described}
            if self.version.text().strip():
                self.result_cfg["version"] = self.version.text().strip()
        self.accept()

from . import theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
