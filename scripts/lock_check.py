#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Does the collection lock work between two machines (e.g. a server writing to a share and a
desktop reaching the same share over SMB)? The lock stops two copies of Emu Tracker working on
one collection at once.

On machine A (e.g. the server), hold the lock for two minutes:
    python3 scripts/lock_check.py hold /path/to/collection
On machine B (e.g. the desktop, the same collection through its network share), meanwhile:
    python3 scripts/lock_check.py try /path/to/collection

"try" prints LOCK WORKS if it sees A's lock (good), or NOT SHARED if it could take the lock
too – then the two machines must be kept apart by timing (see docs/roadmap.md).

In the Docker image (no scripts/ folder there), the same check is:
    docker run --rm -v <collection>:/data --entrypoint python3 ghcr.io/decimus476/emutracker \\
        -c "import sys,time; sys.path.insert(0,'/app/src'); from emutracker import tracker as T
with T.COLLECTION_LOCK.hold(T.emulators_folder('/data')): print('holding', flush=True); time.sleep(120)"
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from emutracker import tracker as T  # noqa: E402


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("hold", "try"):
        sys.exit(__doc__)
    root = T.emulators_folder(Path(sys.argv[2]).expanduser())
    if sys.argv[1] == "hold":
        with T.COLLECTION_LOCK.hold(root):
            print(f"Holding the lock on {root} for 2 minutes - run 'try' on the other machine now.")
            time.sleep(120)
        print("Released.")
        return
    try:
        with T.COLLECTION_LOCK.hold(root):
            print("NOT SHARED: this machine could take the lock while the other one holds it.\n"
                  "Keep the two apart by timing (e.g. the server runs at night).")
    except T.FolderBusy:
        print("LOCK WORKS: this machine sees the other one's lock.")


if __name__ == "__main__":
    main()
