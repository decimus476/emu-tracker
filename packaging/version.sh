#!/bin/sh
# Prints the app version (the single source is __version__ in src/emutracker/__init__.py).
sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$(dirname "$0")/../src/emutracker/__init__.py"
