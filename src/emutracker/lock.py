# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""One copy at a time: the collection lock (.emutracker.lock)."""
import contextlib
import errno
import os
import threading
from pathlib import Path


# --------------------------------------------------------------------------
# One copy at a time
# The app and the command line can both update the same collection - a scheduled run while
# the app is downloading, say. Two of them writing the same manifest or _archive folder at
# once could lose files, so whoever starts work holds a lock on LOCK_FILE in the emulators
# folder, and the other is told to try later. The operating system lets go of the lock when
# the program ends, even after a crash or power cut, so a leftover file never blocks anything.
# --------------------------------------------------------------------------
LOCK_FILE = ".emutracker.lock"


class FolderBusy(RuntimeError):
    """Another copy of Emu Tracker is working on this collection."""
    def __init__(self):
        super().__init__("another copy of Emu Tracker (the app or the command line) is updating "
                         "this collection - try again when it has finished")


def _try_lock(f):
    """Lock open file `f` for this program. False if another program holds it. True also when
    the drive can't lock files at all (some network shares): then we carry on without."""
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK):
            return False                       # (EDEADLK is how Windows says "someone has it")
        _logs.LOG.warning(f"can't lock {LOCK_FILE} ({e}) - carrying on without")
        return True


class CollectionLock:
    """The lock described above, shared by everything in this program. The app runs several
    jobs at once: the first one to start takes the lock, the last one to finish gives it back,
    so an open but idle window never holds up a scheduled run.
        with COLLECTION_LOCK.hold(root): ...     # raises FolderBusy if another copy has it
    One lock per program, not per folder: while it's held, a hold on another root only counts
    as one more user. The app and the command line always lock the emulators folder (root),
    so they still keep apart, also when launchers or tools have folders of their own."""
    def __init__(self):
        self._guard = threading.Lock()
        self._users = 0
        self._file = None

    @contextlib.contextmanager
    def hold(self, root):
        with self._guard:
            if not self._users:
                root = Path(root)
                root.mkdir(parents=True, exist_ok=True)
                f = open(root / LOCK_FILE, "a+")
                if not _try_lock(f):
                    f.close()
                    raise FolderBusy()
                self._file = f
            self._users += 1
        try:
            yield
        finally:
            with self._guard:
                self._users -= 1
                if not self._users:
                    self._file.close()          # closing the file lets go of the lock
                    self._file = None


COLLECTION_LOCK = CollectionLock()


from . import logs as _logs  # noqa: E402,F401  (used inside functions; imported last)
