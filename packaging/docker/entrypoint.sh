#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Starts emutracker.py on /data as the user PUID:PGID (so the files on your share belong to
# you, not root). Any arguments are passed on, e.g. --select (first run), --check, --list.
set -eu

# Without saved choices, a run with no keyboard would download every emulator for every OS.
# Ask for the one interactive setup run first (unless the arguments choose what to do).
if [ ! -f /data/emulators/selection.json ] && [ ! -f /data/selection.json ]; then
    case " $* " in
        *" --select "*|*" --only "*|*" --hoard"*|*" --list-keys "*|*" --help "*|*" -h "*|*" --add-"*) ;;
        *)
            echo "Emu Tracker: no saved choices in /data yet. Run the setup once, interactively:"
            echo "    docker run -it --rm -v <your collection>:/data -v <your config>:/config \\"
            echo "        ghcr.io/decimus476/emutracker --select"
            echo "It asks which emulators, operating systems and CPU types you want and saves them"
            echo "in the collection (emulators/selection.json); scheduled runs use them from then on."
            exit 2
            ;;
    esac
fi

umask "$UMASK"
if [ "$(id -u)" = 0 ]; then
    mkdir -p /config
    chown "$PUID:$PGID" /config /data 2>/dev/null || true
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups \
        python3 /app/emutracker.py --dir /data "$@"
fi
exec python3 /app/emutracker.py --dir /data "$@"            # already started as a plain user
