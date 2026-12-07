#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Emu Tracker's command line. Run with --help, or see README.md. The code is in src/emutracker/."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from emutracker.tracker import main  # noqa: E402

if __name__ == "__main__":
    main()
