# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The log file (<root>/emutracker.log)."""
import contextlib
import logging
import logging.handlers


# --------------------------------------------------------------------------
# Log file (<root>/emutracker.log)
# --------------------------------------------------------------------------
LOG_FILE = "emutracker.log"
OLD_LOG_FILE = "emu_tracker.log"            # its name before 1.7.0 (renamed once, by setup_log)
LOG = logging.getLogger("emutracker")
LOG.addHandler(logging.NullHandler())
LOG.propagate = False


def setup_log(root):
    """Start writing to <root>/emutracker.log (rotated at 1 MB, three old logs kept). A log from
    before 1.7.0 (emu_tracker.log, .1 to .3) is renamed to the new name first."""
    root.mkdir(parents=True, exist_ok=True)
    for n in ("", ".1", ".2", ".3"):
        old, new = root / (OLD_LOG_FILE + n), root / (LOG_FILE + n)
        if old.is_file() and not new.exists():
            with contextlib.suppress(OSError):
                old.rename(new)
    h = logging.handlers.RotatingFileHandler(root / LOG_FILE, maxBytes=1_000_000, backupCount=3,
                                             encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    LOG.addHandler(h)
    LOG.setLevel(logging.INFO)
