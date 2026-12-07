# SPDX-License-Identifier: GPL-3.0-or-later
# The bundled builds' starting point (what emutracker_gui.py is when run from source). It lives
# here, not in the project folder, because PyInstaller searches the start script's own folder
# first – and there emutracker.py (the command-line launch file) would be found instead of the
# emutracker package in src/.
from emutracker.gui import main

main()
