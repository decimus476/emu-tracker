# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""BottomPanel: the download queue and the Activity log."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout,
                               QWidget)

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# Download queue + activity log (bottom panel)
# --------------------------------------------------------------------------
class JobRow(QFrame):
    """One download job in the Downloads panel: its title, state badge (QUEUED / DOWNLOADING /
    DONE...), Pause / Resume / Cancel buttons and a progress bar per file."""
    STATES = {"queued": ("QUEUED", "edge"), "running": ("DOWNLOADING", "blue"),     # label, colour name
              "updated": ("DONE", "green"), "up to date": ("UP TO DATE", "green"), "unpacked": ("UNPACKED", "green"),
              "skipped": ("NOTHING TO DO", "edge"), "failed": ("FAILED", "red"),
              "no disk space": ("NO DISK SPACE", "red"),
              "paused": ("PAUSED", "yellow"), "cancelled": ("CANCELLED", "edge")}

    def __init__(self, title, detail, on_action=None):
        super().__init__()
        self.setObjectName("jobRow")
        self.done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(3)
        top = QHBoxLayout()
        self.title, self.detail = title, detail
        self.finished = {}                      # file key -> ok
        t = QLabel(f"<b>{_card._esc(title)}</b>  <span style='color:{_theme.C['muted']}'>{_card._esc(detail)}</span>")
        self.title_label = t
        t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(t, 1)
        self.state = QLabel()
        self.buttons = {}
        for name, tip in (("pause", "Pause - the partial download is kept and Resume carries on"),
                          ("resume", "Carry on downloading from where it stopped"),
                          ("cancel", "Cancel - the partial download is deleted")):
            b = _theme.flat(QPushButton(name.capitalize()))
            b.setToolTip(tip)
            b.setFixedHeight(26)
            b.setStyleSheet("padding: 1px 10px; border-radius: 8px; font-size: 8pt;")
            b.clicked.connect(lambda _=False, n=name: on_action and on_action(n))
            self.buttons[name] = b
            top.addWidget(b)
        top.addWidget(self.state)
        lay.addLayout(top)
        self.err = QLabel()
        self.err.setWordWrap(True)
        self.err.setStyleSheet(f"color:{_theme.C['red']};")
        self.err.hide()
        lay.addWidget(self.err)
        self.files_lay = QVBoxLayout()
        self.files_lay.setSpacing(2)
        lay.addLayout(self.files_lay)
        self.files = {}
        self.set_state("queued", "")

    def set_state(self, state, detail):
        """Show the job's new state and the buttons that make sense for it."""
        label, color = self.STATES.get(state, (state.upper(), "edge"))
        color = _theme.C[color]
        self.state.setText(label)
        self.state.setStyleSheet(f"background:{color}; color:white; border-radius:7px; padding:1px 8px;"
                                 f" font-weight:bold; font-size:8pt;")
        self.status = state
        self.done = state not in ("queued", "running", "paused")
        self.buttons["pause"].setVisible(state in ("queued", "running"))
        self.buttons["resume"].setVisible(state == "paused")
        self.buttons["cancel"].setVisible(state in ("queued", "running", "paused"))
        if detail and state == "failed":
            self.err.setText(detail)
            self.err.show()

    def file_start(self, key, name, total, already):
        """Add (or reuse) a file's row: its name, a progress bar and a size / speed line."""
        if key not in self.files:
            row = QHBoxLayout()
            lab = QLabel(name)
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            bar = QProgressBar()
            bar.setFixedWidth(260)
            bar.setTextVisible(False)          # text is unreadable over the green blocks
            info = QLabel()
            info.setObjectName("muted")
            info.setFixedWidth(170)
            info.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(lab, 1)
            row.addWidget(info)
            row.addWidget(bar)
            self.files_lay.addLayout(row)
            self.files[key] = [info, bar, total]
        self.files[key][2] = total
        self.files[key][1].setRange(0, 1000 if total else 0)     # 0..0 = busy, size unknown
        self.file_update(key, already)

    def file_update(self, key, done):
        info, bar, total = self.files[key]
        if total:
            bar.setValue(int(done * 1000 / total))
            info.setText(f"{T.human(done)} / {T.human(total)}")
        else:
            info.setText(T.human(done))

    def file_status(self, key, text):
        if key in self.files:
            self.files[key][0].setText(text)

    def file_finish(self, key, ok):
        if key in self.files:
            info, bar, _total = self.files[key]
            bar.setRange(0, 1000)
            bar.setValue(1000 if ok else bar.value())
            info.setText("✓ done" if ok else "✗ failed")
            self.finished[key] = ok
            self._color_file(key)

    def _color_file(self, key):
        info, bar, _ = self.files[key]
        ok = self.finished[key]
        info.setStyleSheet(f"color:{_theme.C['green'] if ok else _theme.C['red']}; font-weight:bold;")
        if not ok:
            bar.setStyleSheet(f"QProgressBar::chunk {{ background: {_theme.C['red']}; }}")

    def recolor(self):
        """After a theme change."""
        self.title_label.setText(f"<b>{_card._esc(self.title)}</b>  "
                                 f"<span style='color:{_theme.C['muted']}'>{_card._esc(self.detail)}</span>")
        self.err.setStyleSheet(f"color:{_theme.C['red']};")
        self.set_state(self.status, "")
        for key in self.finished:
            self._color_file(key)


class BottomPanel(QTabWidget):
    """The panel at the bottom of the window: the Downloads tab (one JobRow per job) and the
    Activity log tab (everything the background work prints)."""
    def __init__(self, on_action=None):
        super().__init__()
        self.setObjectName("bottom")          # its tabs can have their own colour (bottom_accent)
        self.jobs = {}
        self.on_action = on_action            # (job id, "pause" / "resume" / "cancel")
        dl = QWidget()
        dl.setObjectName("page")
        v = QVBoxLayout(dl)
        v.setContentsMargins(8, 8, 8, 8)
        top = QHBoxLayout()
        self.summary = QLabel("No downloads yet. Expand an emulator and press Download.")
        self.summary.setObjectName("muted")
        clear = _theme.flat(QPushButton("Clear finished"))
        clear.clicked.connect(self.clear_finished)
        top.addWidget(self.summary, 1)
        top.addWidget(clear)
        v.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("listInner")
        self.jobs_lay = QVBoxLayout(inner)
        self.jobs_lay.setContentsMargins(0, 0, 4, 0)
        self.jobs_lay.setSpacing(5)
        self.jobs_lay.addStretch()
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)
        self.addTab(dl, "Downloads")

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.addTab(self.log, "Activity log")

    def job_state(self, job_id, state, detail):
        if state == "queued":
            title, _, label = detail.partition("|")
            row = JobRow(title, label, lambda action, j=job_id: self.on_action and self.on_action(j, action))
            self.jobs[job_id] = row
            self.jobs_lay.insertWidget(0, row)
            self.setCurrentIndex(0)
        elif job_id in self.jobs:
            self.jobs[job_id].set_state(state, detail)
        self.update_summary()

    def update_summary(self):
        active = sum(r.status in ("queued", "running") for r in self.jobs.values())
        failed = sum(r.done and r.state.text() in ("FAILED", "NO DISK SPACE") for r in self.jobs.values())
        self.setTabText(0, f"Downloads ({active})" if active else "Downloads")
        if self.jobs:
            paused = sum(r.status == "paused" for r in self.jobs.values())
            self.summary.setText(f"{active} active   ·   {sum(r.done for r in self.jobs.values())} finished"
                                 + (f"   ·   {paused} paused" if paused else "")
                                 + (f"   ·   {failed} failed - see the Activity log" if failed else ""))

    def remove_row(self, job_id):
        row = self.jobs.pop(job_id, None)
        if row is not None:
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self.update_summary()

    def clear_finished(self):
        for jid in [j for j, r in self.jobs.items() if r.done]:
            self.remove_row(jid)


from . import card as _card, theme as _theme  # noqa: E402,F401  (used inside functions; imported last)
