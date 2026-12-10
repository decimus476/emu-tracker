# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""NotesDialog: a release's notes (the Notes button); AppNotesDialog: Emu Tracker's own."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QPushButton, QTabWidget, QTextBrowser,
                               QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# Release notes window (the card's Notes button)
# --------------------------------------------------------------------------
def _html_to_markdown(line):
    """HTML inside Markdown notes (badges, <a>, <br>...) as plain Markdown: Qt's Markdown reader
    drops most of a document that contains raw HTML (gopher64's notes start with an itch.io
    badge). Links stay links, images go, other tags are removed."""
    line = re.sub(r"<img\b[^>]*>", "", line, flags=re.I)
    line = re.sub(r"<br\s*/?>", "  \n", line, flags=re.I)

    def link(m):
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        return f"[{text}]({m.group(1)})" if text else ""
    line = re.sub(r"""<a\b[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>""", link, line, flags=re.I | re.S)
    return re.sub(r"</?[a-zA-Z][^>]*>", "", line)


def notes_markdown(text):
    """Release notes ready for Qt's Markdown view. GitHub-style: a single line break is shown
    as one (standard Markdown would join the lines into a paragraph), and HTML is turned into
    Markdown. Code blocks are left alone."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            out.append(line)
            continue
        if not fenced:
            line = _html_to_markdown(line)
        out.append(line if fenced or not line.strip() else line.rstrip() + "  ")
    return "\n".join(out)


CHANGELOG_HEADING = re.compile(r"what'?s\s+(changed|new)|change\s*log|^changes$|release\s+notes", re.I)


def scroll_to_changelog(view):
    """Open release notes at their changelog when it comes after other text (some projects
    put download instructions first): the first heading like "What's Changed" / "Changelog"."""
    block = view.document().firstBlock()
    while block.isValid():
        if block.blockFormat().headingLevel() and CHANGELOG_HEADING.search(block.text().strip()):
            if block != view.document().firstBlock():
                top = view.document().documentLayout().blockBoundingRect(block).top()
                view.verticalScrollBar().setValue(int(top))
            return
        block = block.next()


class NotesDialog(QDialog):
    """Release notes for one emulator: a tab per channel (stable / nightly) when it follows both."""

    def __init__(self, parent, entry, tabs):
        super().__init__(parent)
        self.setWindowTitle(f"{entry.name} - release notes")
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        views = QTabWidget() if len(tabs) > 1 else None
        for label, rel in tabs:
            page = QWidget()
            pl = QVBoxLayout(page)
            pl.setContentsMargins(0, 6, 0, 0) if views else pl.setContentsMargins(0, 0, 0, 0)
            head = QLabel(f"{entry.name} {rel.version}" + (f"  ·  released {rel.date}" if rel.date else ""))
            head.setObjectName("h2")
            pl.addWidget(head)
            links = self.links(entry, rel)
            if links:
                pl.addWidget(links)
            view = QTextBrowser()
            view.setOpenLinks(False)            # links open in the browser, not in this box
            view.anchorClicked.connect(_dialogs.open_url)
            view.setMarkdown(notes_markdown(rel.notes))
            QTimer.singleShot(0, lambda v=view: scroll_to_changelog(v))      # once it's laid out
            pl.addWidget(view, 1)
            if views:
                views.addTab(page, label)
            else:
                lay.addWidget(page, 1)
        if views:
            lay.addWidget(views, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def links(entry, rel):
        """Clickable links under the title: the project (repository / website) and this release."""
        def link(url, text=None):
            short = text or re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
            return f"<a href='{_card._esc(url)}' style='color: {_theme.C['purple']};'>{_card._esc(short)}</a>"
        parts = []
        project = T.project_page(entry.cfg)
        if project:
            parts.append("Project: " + link(project))
        release = rel.url or T.release_page(entry.cfg)
        if release and release != project:
            parts.append("This release: " + link(release, rel.version if rel.url else None))
        if not parts:
            return None
        lab = QLabel("&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts))
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(False)       # opened with open_url (clean environment in bundles)
        lab.linkActivated.connect(lambda url: _dialogs.open_url(QUrl(url)))
        lab.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lab.setToolTip("Opens in your web browser")
        return lab


class AppNotesDialog(QDialog):
    """Emu Tracker's own release notes (from CHANGELOG.md, through its GitHub releases): the
    versions newer than yours (the "New version" notice) or yours (Settings > About)."""

    def __init__(self, parent, title, intro, releases, page):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(700, 560)
        lay = QVBoxLayout(self)
        head = QLabel(title)
        head.setObjectName("h2")
        lay.addWidget(head)
        if intro:
            lay.addWidget(QLabel(intro))
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)            # links open in the browser, not in this box
        self.view.anchorClicked.connect(_dialogs.open_url)
        self.view.setMarkdown(notes_markdown(T.app_releases_markdown(releases)))
        lay.addWidget(self.view, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        if page:
            go = _theme.face(QPushButton("Download page" if intro else "Open on GitHub"), "purple")
            go.clicked.connect(lambda: _dialogs.open_url(QUrl(page)))
            bb.addButton(go, QDialogButtonBox.ActionRole)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


from . import card as _card, dialogs as _dialogs, theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
