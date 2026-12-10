# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Thread -> GUI plumbing: Bridge signals, the Activity log stream, download progress."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


# --------------------------------------------------------------------------
# Thread -> GUI plumbing
# --------------------------------------------------------------------------
class Bridge(QObject):
    """Qt signals the background threads use to tell the window what happened (Qt widgets may
    only be changed from the main thread; a signal hands the news over safely)."""
    log = Signal(str)
    release_ready = Signal(str, bool)                 # entry id, nightly
    icon_ready = Signal(str, bytes)
    job_state = Signal(int, str, str)                 # job id, state, detail
    file_start = Signal(int, str, str, object, object)  # job, file key, name, total, already
    file_update = Signal(int, str, object)
    file_status = Signal(int, str, str)
    file_finish = Signal(int, str, bool)
    entry_changed = Signal(str)
    verify_done = Signal(str, bool, str)              # kind, all OK?, why it couldn't run ("" = it ran)
    token_checked = Signal(object, str)
    app_update = Signal(object, str)                  # the app's releases (T.app_releases), error
    definitions = Signal(object, str)                 # data, error
    usage_ready = Signal(object)                      # {entry id: (current bytes, archived bytes)}
    trim_done = Signal(int, object)                   # versions removed, bytes freed
    move_done = Signal(str, int, object)              # kind, folders moved, problems (list of text)


class GuiStream:
    """sys.stdout replacement: whole lines from any thread go to the activity log."""

    def __init__(self, bridge, real):
        self.bridge, self.real, self.local = bridge, real, threading.local()
        self.encoding = "utf-8"

    def write(self, text):
        """Pass printed text on to the Activity log, a whole line at a time (each thread keeps its
        own unfinished line), and to the real terminal if there is one."""
        buf = getattr(self.local, "buf", "") + text
        *lines, rest = buf.split("\n")
        self.local.buf = rest
        for line in lines:
            if line.strip():
                self.bridge.log.emit(line.rstrip())
        if self.real:
            try:
                self.real.write(text)
            except Exception:
                pass
        return len(text)

    def flush(self):
        if self.real:
            try:
                self.real.flush()
            except Exception:
                pass

    def isatty(self):
        return False


class JobCancelled(Exception):
    """Raised inside a download when you press Cancel (the partial file is deleted)."""


def make_progress_cls(bridge, job_id, worker):
    """A drop-in for tracker.Progress that reports to the download queue panel, and
    stops the download when the job is paused (partial file kept, resumed later) or
    cancelled (partial file deleted)."""
    def check():
        flag = worker.flags.get(job_id)
        if flag == "pause":
            raise T.DownloadInterrupted("paused")
        if flag == "cancel":
            raise JobCancelled("cancelled")

    class GuiProgress:
        """Download progress for one job, in the shape tracker's process() expects: reports
        each file's progress to the Downloads panel, and stops the download when the job
        is paused or cancelled."""
        def __init__(self, planned_sizes):
            self.lock, self.done, self.last = threading.Lock(), {}, {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def start(self, key, name, total, already=0):
            worker.part_keys.setdefault(job_id, set()).add(key)
            check()
            with self.lock:
                self.done[key], self.last[key] = already, 0.0
            bridge.file_start.emit(job_id, key, name, total or 0, already)

        def update(self, key, nbytes):
            check()
            with self.lock:
                self.done[key] += nbytes
                now = time.monotonic()
                if now - self.last[key] < 0.1:
                    return
                self.last[key], done = now, self.done[key]
            bridge.file_update.emit(job_id, key, done)

        def status(self, key, text):
            bridge.file_status.emit(job_id, key, text)

        def finish(self, key, ok=True):
            bridge.file_finish.emit(job_id, key, ok)

        def print_above(self, text):
            print(text)
    return GuiProgress
