# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""ListPage: the Emulators / Launchers / Tools tabs."""
from __future__ import annotations

from pathlib import Path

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
        self.only_favs = QCheckBox("★ Favourites")
        self.only_favs.setToolTip("Only show your favourites")
        self.show_hidden = QCheckBox("Show hidden")
        self.show_hidden.setToolTip("Also show the entries you've hidden")
        self.only_favs.toggled.connect(self.apply_filter)
        self.show_hidden.toggled.connect(self.apply_filter)
        check = _theme.face(QPushButton("Check for updates"), "x")
        check.setToolTip("Ask every source for its latest release")
        check.clicked.connect(self.check_all)
        upd = _theme.face(QPushButton("Update all"), "a")
        upd.setToolTip("Download newer versions of everything you have on this page")
        upd.clicked.connect(lambda: self.app.queue_update(self.entries()))
        bar.addWidget(self.search, 1)
        bar.addWidget(self.only_favs)
        bar.addWidget(self.only_installed)
        bar.addWidget(self.only_updates)
        bar.addWidget(self.show_hidden)
        bar.addWidget(check)
        bar.addWidget(upd)
        self.get_all = _theme.face(QPushButton("Download all"), "y")
        self.get_all.clicked.connect(lambda: self.app.download_all(
            [c.entry for c in self.cards.values() if not c.hidden]))
        bar.addWidget(self.get_all)
        self.update_collection()
        add = _theme.face(QPushButton("+ Custom"), "b")
        add.setToolTip(f"Add your own {T.CUSTOM_WHAT[kind]} from a GitHub repository or a download link")
        add.clicked.connect(lambda: self.app.add_custom(kind))
        bar.addWidget(add)
        verify = _theme.face(QPushButton("Verify files"), "y")
        verify.setToolTip(f"Check every downloaded and archived {T.CUSTOM_WHAT[kind]} file on this tab "
                          "against its recorded checksum")
        verify.clicked.connect(lambda: self.app.verify(kind))
        bar.addWidget(verify)
        lay.addLayout(bar)
        self.count_lab = QLabel()
        self.count_lab.setObjectName("muted")
        lay.addWidget(self.count_lab)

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
        return [c.entry for c in self.cards.values()]

    def update_collection(self):
        """Label / explain the Download all button for the Collection setting."""
        mode = self.app.cfg.get("collection", "normal")
        _, label, help_text = _config.COLLECTIONS.get(mode, _config.COLLECTIONS["normal"])
        self.get_all.setText(label)
        self.get_all.setToolTip(help_text + "\nOnly the operating systems ticked in Settings; hidden entries "
                                "are skipped. Asks first (Settings > Downloads > Collection).")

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
        """Favourites first, then by name (custom emulators after the built-in ones)."""
        cards = sorted(self.cards.values(), key=lambda c: (not c.favorite, bool(c.entry.cfg.get("custom")),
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
        for c in self.cards.values():
            for ch in c.channels:
                self.app.worker.fetch(c.entry, ch)
        self.app.statusBar().showMessage(f"Checking {len(self.cards)} source(s)...", 5000)

    def refresh_all(self):
        for c in self.cards.values():
            c.refresh()
        self.apply_filter()

    def apply_filter(self):
        """Show only the cards that match the search words and the ticked filters, and update the
        "Showing X of Y" line."""
        words = self.search.text().lower().split()
        shown = 0
        for c in self.cards.values():
            ok = all(w in c.entry.search_text() for w in words)
            ok &= not c.hidden or self.show_hidden.isChecked()
            ok &= not self.only_favs.isChecked() or c.favorite
            ok &= not self.only_installed.isChecked() or c.installed
            ok &= not self.only_updates.isChecked() or bool(c.outdated)
            c.setVisible(ok)
            shown += ok
        n_upd = sum(bool(c.outdated) for c in self.cards.values())
        n_have = sum(c.installed for c in self.cards.values())
        n_hidden = sum(c.hidden for c in self.cards.values())
        self.count_lab.setText(f"Showing {shown} of {len(self.cards)}   ·   {n_have} installed"
                               f"   ·   {n_upd} with updates"
                               + (f"   ·   {n_hidden} hidden" if n_hidden else ""))


from . import card as _card, config as _config, theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
