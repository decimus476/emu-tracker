#!/bin/sh
# Prints the app version (the single source is __version__ in emu_gui.py).
sed -n 's/^__version__ = "\(.*\)"/\1/p' "$(dirname "$0")/../emu_gui.py"
