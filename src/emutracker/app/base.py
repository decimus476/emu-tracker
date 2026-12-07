# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Names, resources (assets/), bundled-build helpers, open_url."""
from __future__ import annotations

import os
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent.parent  # src/emutracker
PROJECT = HERE.parent.parent                    # the folder with emutracker_gui.py and assets/
from .. import tracker as T  # noqa: E402


APP_NAME = "Emu Tracker"
APP_ID = "emutracker"
OLD_APP_IDS = ("emu-tracker",)              # before 1.7.0: still accepted in Backup files
# The project's GitHub repository ("owner/repo"). Set this when the project is published:
# it switches on the app-update check and downloading the emulator list from
# definitions/emulators.json. EMUTRACKER_REPO overrides it (for testing).
APP_REPO = T.APP_REPO
FROZEN = getattr(sys, "frozen", False)      # running from a PyInstaller build


def resource(name):
    """A file shipped with the app (assets/...): next to this script, inside a PyInstaller
    bundle, or in the installed share folder."""
    for base in (Path(getattr(sys, "_MEIPASS", PROJECT)), PROJECT):
        p = base / "assets" / name
        if p.exists():
            return p
    return None


def _use_bundled_certs():
    """HTTPS certificates for bundled builds. A Python packaged with PyInstaller looks for
    the CA bundle where its build machine kept it, which often doesn't exist on the user's
    system (macOS never has one), so every download would fail. certifi ships its own."""
    if os.environ.get("SSL_CERT_FILE"):
        return
    if FROZEN or sys.platform in ("darwin", "win32"):
        try:
            import certifi
            os.environ["SSL_CERT_FILE"] = certifi.where()
        except ImportError:
            pass


_use_bundled_certs()


T.prefer_ipv4()
