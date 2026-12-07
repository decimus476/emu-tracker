# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Imported first by every test module: point the app's settings and cache folders at a
throwaway folder, so no test can touch (or move, see tracker.move_old_app_dirs) the real
ones of whoever runs the tests."""
import atexit
import os
import shutil
import tempfile

_home = tempfile.mkdtemp(prefix="emutracker-tests-")
atexit.register(shutil.rmtree, _home, ignore_errors=True)
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                 ("APPDATA", "appdata"), ("LOCALAPPDATA", "localappdata")):
    os.environ[var] = os.path.join(_home, sub)
os.environ["HOME"] = _home                     # macOS: ~/Library/...
