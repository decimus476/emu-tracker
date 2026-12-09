# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Shared values: the GitHub token holder, user agent, OS names, write_safely."""
import contextlib
import os
import threading
from pathlib import Path


# GitHub token (optional): raises GitHub's limit from 60 checks an hour to 5,000.
# It is kept in the app's settings folder (token_file()), never in the download folder.
TOKEN_FILE = "github_token.txt"
GITHUB = {"token": "", "source": ""}      # filled in by load_github_token()
# Starts the message for a request refused by a rate limit (GitHub's hourly checks). Such a
# failure is not the download source's fault, so it doesn't count towards "keeps failing".
RATE_LIMITED = "rate limit reached"

UA = "Mozilla/5.0 (compatible; emutracker/1.0)"
ALL_OSES = ["Windows", "Linux", "macOS", "Android", "iOS"]


def write_safely(path, text, private=False):
    """Write a text file so it is never left half-written. The text goes to a temporary file
    next to it, which is saved to disk and then swapped in under the real name in one step.
    A crash, power cut or full disk part-way through leaves the old file as it was, instead of
    a damaged one (a damaged manifest.json would make the next run download everything again).
    The temporary name includes the process and thread, so parallel writes don't share one.
    private=True: only you can read the file (0600; no effect on Windows) - for the GitHub token."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        # private: made readable by you only from the start, not after the token is in it
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o666)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())         # really on the disk before it takes the real name
        if private:
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()                 # don't leave the temporary file behind
        raise


def _write_private(path, text):
    """Write a file only you can read (0600) - for the GitHub token."""
    write_safely(path, text, private=True)
