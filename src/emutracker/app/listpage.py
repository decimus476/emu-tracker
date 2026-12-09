# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""ListPage: the Emulators / Launchers / Tools tabs."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# Emulators / Launchers / Tools page
# --------------------------------------------------------------------------
class ListPage(QWidget):
    """The Emulators, Launchers or Tools tab: the toolbar (search, filters, Check for updates, Update all,
    Download all...) above a scrolling list of cards."""
    def __init__(self, app, kind, entries):
        super().__init__()
        self.app, self.kind = app, kind
        self.setObjectName("page")
        self.cards = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 6)

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name or system (e.g. SNES, PlayStation 2)..." if kind == "emulator"
                                       else "Search name or description...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        self.only_installed = QCheckBox("Installed")
        self.only_updates = QCheckBox("Updates")
        self.only_installed.setToolTip("Only show what you have downloaded")
        self.only_updates.setToolTip("Only show entries with a newer version than yours")
        self.only_installed.toggled.connect(self.apply_filter)
        self.only_updates.toggled.connect(self.apply_filter)
        check = _theme.face(QPushButton("Check for updates"), "blue")
        check.setToolTip("Ask the source of everything you follow on this tab for its latest release")
        check.clicked.connect(self.check_all)
        upd = _theme.face(QPushButton("Update all"), "purple")
        upd.setToolTip("Download newer versions of everything you have and follow on this tab")
        upd.clicked.connect(lambda: self.app.queue_update(self.entries()))
        bar.addWidget(self.search, 1)
        bar.addWidget(self.only_installed)
        bar.addWidget(self.only_updates)
        bar.addWidget(check)
        bar.addWidget(upd)
        self.get_all = _theme.face(QPushButton("Download all"), "green")
        self.get_all.clicked.connect(lambda: self.app.download_all(self.entries()))
        bar.addWidget(self.get_all)
        self.update_collection()
        add = _theme.face(QPushButton("+ Custom"), "yellow")
        add.setToolTip(f"Add your own {T.CUSTOM_WHAT[kind]} from a GitHub repository or a download link")
        add.clicked.connect(lambda: self.app.add_custom(kind))
        bar.addWidget(add)
        verify = _theme.face(QPushButton("Verify files"), "green")
        verify.setToolTip(f"Check every downloaded and archived {T.CUSTOM_WHAT[kind]} file on this tab "
                          "against its recorded checksum")
        verify.clicked.connect(lambda: self.app.verify(kind))
        bar.addWidget(verify)
        lay.addLayout(bar)
        self.count_lab = QLabel()
        self.count_lab.setObjectName("muted")
        lay.addWidget(self.count_lab)
        # nothing followed on this tab yet: say where to choose
        self.empty = QFrame()
        self.empty.setObjectName("section")
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(16, 14, 16, 14)
        what = {"emulator": "emulators", **{k: s["what"] for k, s in T.SIDE_LISTS.items()}}[kind]
        msg = QLabel(f"You don't follow any {what} yet. Choose the ones to keep up to date on the "
                     f"Follow tab.")
        msg.setWordWrap(True)
        el.addWidget(msg)
        go = _theme.face(QPushButton("Choose on the Follow tab"), "blue")
        go.clicked.connect(lambda: self.app.show_follow(kind))
        el.addWidget(go, 0, Qt.AlignLeft)
        self.empty.hide()
        lay.addWidget(self.empty)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("listInner")
        self.list_lay = QVBoxLayout(inner)
        self.list_lay.setContentsMargins(0, 4, 6, 4)
        self.list_lay.setSpacing(8)
        self.list_lay.addStretch()
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)
        self.scroll = scroll
        for e in entries:
            self.add_entry(e)

    def entries(self):
        """The entries you follow on this tab (what its buttons cover)."""
        return [c.entry for c in self.cards.values() if c.followed]

    def update_collection(self):
        """Label / explain the Download all button for the Collection setting."""
        mode = self.app.cfg.get("collection", "normal")
        _, label, help_text = _config.COLLECTIONS.get(mode, _config.COLLECTIONS["normal"])
        self.get_all.setText(label)
        self.get_all.setToolTip(help_text + "\nOnly the systems, Linux formats and CPU types chosen on the "
                                "Follow tab. Asks first (Follow > Collection).")

    def add_entry(self, entry):
        card = _card.Card(self.app, entry)
        self.cards[entry.id] = card
        self.list_lay.insertWidget(self.list_lay.count() - 1, card)
        data = self.app.worker.icon(entry)
        if data:
            card.set_icon(data)
        card.refresh()
        self.resort()

    def resort(self):
        """By name (custom emulators after the built-in ones)."""
        cards = sorted(self.cards.values(), key=lambda c: (bool(c.entry.cfg.get("custom")),
                                                             c.entry.name.lower()))
        for i, c in enumerate(cards):
            self.list_lay.removeWidget(c)
            self.list_lay.insertWidget(i, c)
        self.apply_filter()

    def remove_entry(self, eid):
        card = self.cards.pop(eid, None)
        if card:
            card.setParent(None)
            card.deleteLater()
        self.apply_filter()

    def check_all(self):
        cards = [c for c in self.cards.values() if c.followed]
        for c in cards:
            for ch in c.channels:
                self.app.worker.fetch(c.entry, ch)
        self.app.statusBar().showMessage(f"Checking {len(cards)} source(s)...", 5000)

    def refresh_all(self):
        for c in self.cards.values():
            c.refresh()
        self.apply_filter()

    def apply_filter(self):
        """Show only the cards that match the search words and the ticked filters, and update the
        "Showing X of Y" line."""
        words = self.search.text().lower().split()
        shown = 0
        followed = [c for c in self.cards.values() if c.followed]
        for c in self.cards.values():
            ok = c.followed and all(w in c.entry.search_text() for w in words)
            ok &= not self.only_installed.isChecked() or c.installed
            ok &= not self.only_updates.isChecked() or bool(c.outdated)
            c.setVisible(ok)
            shown += ok
        n_upd = sum(bool(c.outdated) for c in followed)
        n_have = sum(c.installed for c in followed)
        self.count_lab.setText(f"Showing {shown} of {len(followed)} followed   ·   {n_have} installed"
                               f"   ·   {n_upd} with updates")
        self.empty.setVisible(not followed)
        self.scroll.setVisible(bool(followed))


from . import card as _card, config as _config, theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
