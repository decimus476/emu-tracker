# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""FilesDialog: an entry's files (the card's Files button) - the current version per channel
and the older versions in _archive, each with Show in folder and Delete; Delete all files."""
from __future__ import annotations

import subprocess
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import tracker as T  # noqa: E402


def show_in_folder(path):
    """Open the file manager at `path`'s folder, with it selected where the system allows."""
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(path)])
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)], env=T.child_env())
            return
        from PySide6.QtDBus import QDBusConnection, QDBusInterface
        fm = QDBusInterface("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                            "org.freedesktop.FileManager1", QDBusConnection.sessionBus())
        if fm.isValid():
            reply = fm.call("ShowItems", [QUrl.fromLocalFile(str(path)).toString()], "")
            if not reply.errorName():
                return
    except (OSError, ImportError):
        pass
    _dialogs.open_url(QUrl.fromLocalFile(str(path.parent)))


def _danger(btn):
    """A red-outlined button (Delete): the same red in every theme."""
    btn.setProperty("danger", "true")
    return btn


def _solid_red(btn):
    """A message box's own button as a red face button (set after Qt has styled it)."""
    btn.setProperty("face", "red")
    _theme.repolish(btn)
    return btn


def _question(parent, text, info):
    """A warning box wide enough for a few lines of file sizes."""
    box = QMessageBox(QMessageBox.Warning, _base.APP_NAME, text, parent=parent)
    box.setInformativeText(info)
    box.setStyleSheet("QLabel#qt_msgbox_informativelabel { min-width: 460px; }")
    return box


class FilesDialog(QDialog):
    """What's on disk for one entry, from T.stored_files. Deleting asks first, then goes
    through the window (MainWindow.delete_files), which refreshes the card."""

    def __init__(self, app, entry):
        super().__init__(app)
        self.app, self.entry = app, entry
        self.setWindowTitle(f"{entry.name} - files")
        self.resize(760, 600)
        self.lay = QVBoxLayout(self)
        self.body = None
        self.fill()

    @property
    def folder(self):
        return self.entry.folder(self.app.cfg.root)

    def fill(self):
        """(Re)build the window's contents from what's on disk now."""
        if self.body is not None:
            _theme.clear_layout(self.lay)
        self.listing = T.stored_files(self.folder)
        base = self.app.cfg.root.parent if self.app.cfg.root else self.folder.parent
        try:
            where = self.folder.relative_to(base).as_posix()
        except ValueError:
            where = str(self.folder)
        head = QLabel(f"{_card._esc(self.entry.name)} files")
        head.setObjectName("h2")
        self.lay.addWidget(head)
        place = QLabel(f"In your collection: <b>{_card._esc(where)}</b><br>"
                       f"<span style='color:{_theme.C['muted']}'>{_card._esc(str(self.folder))}</span>")
        place.setTextFormat(Qt.RichText)
        place.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lay.addWidget(place)

        inner = QWidget()
        g = QVBoxLayout(inner)
        g.setContentsMargins(4, 4, 12, 12)
        g.setSpacing(4)
        self.rows = {}                                 # path -> (row widget, Delete button)
        if self.listing.empty:
            none = QLabel("Nothing downloaded yet." if not self.folder.exists() else
                          "No files downloaded by Emu Tracker here.")
            none.setObjectName("muted")
            g.addWidget(none)
        for channel, files in self.listing.current:
            label = "CURRENT VERSION" if channel == "stable" else f"CURRENT {self.entry.nightly_label.upper()} BUILD"
            self._section(g, f"{label} · {files[0].version}")
            for f in files:
                self._row(g, f)
        if self.listing.older:
            self._section(g, "OLDER VERSIONS (_ARCHIVE)")
            for version, files in self.listing.older:
                sub = QLabel(f"<b>{_card._esc(version or 'unknown version')}</b>")
                g.addSpacing(4)
                g.addWidget(sub)
                for f in files:
                    self._row(g, f)
        g.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(inner)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.lay.addWidget(scroll, 1)

        foot = QHBoxLayout()
        self.delete_all_btn = _danger(QPushButton("Delete all files"))
        self.delete_all_btn.setToolTip("Delete every file of this entry, current and older versions (asks first)")
        self.delete_all_btn.clicked.connect(self.ask_delete_all)
        self.delete_all_btn.setEnabled(not self.listing.empty)
        foot.addWidget(self.delete_all_btn)
        foot.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        foot.addWidget(bb)
        self.lay.addLayout(foot)
        self.body = inner

    @staticmethod
    def _section(g, text):
        h = QLabel(text)
        h.setObjectName("h2")
        g.addSpacing(10)
        g.addWidget(h)

    def _row(self, g, f):
        row = QWidget()
        row.setObjectName("assetRow")
        r = QHBoxLayout(row)
        r.setContentsMargins(0, 3, 0, 3)
        name = QLabel(_card._esc(f.name) + ("/ <span style='color:%s'>(unpacked folder)</span>" % _theme.C["muted"]
                                             if f.folder else ""))
        name.setWordWrap(True)
        name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r.addWidget(name, 1)
        size = QLabel(T.human(f.size))
        size.setObjectName("muted")
        size.setMinimumWidth(70)
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        r.addWidget(size)
        show = _theme.small(_theme.flat(QPushButton("Show in folder")))
        show.clicked.connect(lambda _=False, p=self.folder / f.path: show_in_folder(p))
        r.addWidget(show)
        delete = _theme.small(_danger(QPushButton("Delete")))
        delete.clicked.connect(lambda _=False, f=f: self.ask_delete(f))
        r.addWidget(delete)
        g.addWidget(row)
        self.rows[f.path] = (row, delete)

    # -- the questions --
    def ask_delete(self, f):
        where = f.path.rsplit("/", 1)[0] if "/" in f.path else self.entry.name
        what = (f"An older version of {self.entry.name} ({f.version or 'unknown version'}, in {where})"
                if f.archived else f"The current {self.entry.name} {f.version} ({where})")
        box = _question(self, f"Delete {f.name.rsplit('/', 1)[-1]}?", f"{what}, {T.human(f.size)}.\nIt's deleted for good; this can't be undone."
                               + ("" if f.archived else "\n\n" + self.comes_back(one=True)))
        cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        yes = _solid_red(box.addButton("Delete", QMessageBox.AcceptRole))
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is yes:
            self.app.delete_files(self.entry, [f.path], self)

    def comes_back(self, one=False):
        """What happens after deleting, for the Collection setting."""
        them = "it" if one else "them"
        if self.app.hoarding:
            return (f"Your collection is a data hoard, so Download all and Update all bring {them} back"
                    + ("" if one else " - unless you stop following it (Delete and unfollow)") + ".")
        return f"Your collection is Normal, so {'it stays' if one else 'they stay'} deleted: Download brings {them} back."

    def ask_delete_all(self):
        lst = self.listing
        lines = []
        for channel, files in lst.current:
            label = "Current version" if channel == "stable" else f"Current {self.entry.nightly_label} build"
            lines.append(f"{label} {files[0].version}: {len(files)} file(s), {T.human(sum(f.size for f in files))}")
        if lst.older:
            files = [f for _, fs in lst.older for f in fs]
            lines.append(f"Older versions {', '.join(v or 'unknown' for v, _ in lst.older)}: "
                         f"{len(files)} file(s), {T.human(sum(f.size for f in files))}")
        box = _question(self, f"Delete all {self.entry.name} files?", "\n".join(lines) + f"\n\nThey're deleted for good, freeing {T.human(lst.size)}. "
                               f"This can't be undone.\n\n{self.comes_back()}")
        followed = self.entry.id in self.app.followed
        and_unfollow = box.addButton("Delete and unfollow", QMessageBox.DestructiveRole) if followed else None
        cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        yes = _solid_red(box.addButton("Delete files", QMessageBox.AcceptRole))
        box.setDefaultButton(cancel)
        box.exec()
        picked = box.clickedButton()
        if picked is yes or (and_unfollow is not None and picked is and_unfollow):
            self.app.delete_files(self.entry, None, self, unfollow=picked is and_unfollow)


from . import base as _base, card as _card, dialogs as _dialogs, theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
