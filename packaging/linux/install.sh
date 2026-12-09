#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Install Emu Tracker's files into a package root (used by the .deb, .rpm, Arch and Nix builds).
#
#   packaging/linux/install.sh DESTDIR [PREFIX]      PREFIX defaults to /usr
#
# Layout:  PREFIX/bin/emutracker                         launcher (skipped with NO_LAUNCHER=1)
#          PREFIX/share/emutracker/{emutracker_gui.py,emutracker.py,src/emutracker/,definitions/,assets/}
#          PREFIX/share/applications/emutracker.desktop
#          PREFIX/share/icons/hicolor/<size>/apps/emutracker.png   (16 to 512 px)
set -eu
dest=$1
prefix=${2-/usr}
src=$(cd "$(dirname "$0")/../.." && pwd)
share="$dest$prefix/share"

install -Dm644 "$src/emutracker_gui.py"               "$share/emutracker/emutracker_gui.py"
install -Dm644 "$src/emutracker.py"                   "$share/emutracker/emutracker.py"
install -Dm644 "$src/definitions/emulators.json"      "$share/emutracker/definitions/emulators.json"
for f in "$src"/src/emutracker/*.py "$src"/src/emutracker/app/*.py; do
    install -Dm644 "$f" "$share/emutracker/${f#"$src"/}"
done
install -Dm644 "$src/assets/emutracker.png"          "$share/emutracker/assets/emutracker.png"
install -Dm644 "$src/assets/trivia.txt"               "$share/emutracker/assets/trivia.txt"
install -Dm644 "$src/assets/fonts/RussoOne-Regular.ttf" "$share/emutracker/assets/fonts/RussoOne-Regular.ttf"
install -Dm644 "$src/assets/fonts/OFL.txt"            "$share/emutracker/assets/fonts/OFL.txt"
install -Dm644 "$src/packaging/linux/emutracker.desktop" "$share/applications/emutracker.desktop"
for icon in "$src"/assets/icons/*/emutracker.png; do
    size=$(basename "$(dirname "$icon")")
    install -Dm644 "$icon" "$share/icons/hicolor/$size/apps/emutracker.png"
done

if [ "${NO_LAUNCHER-}" != 1 ]; then
    mkdir -p "$dest$prefix/bin"
    cat > "$dest$prefix/bin/emutracker" <<LAUNCHER
#!/bin/sh
exec /usr/bin/env python3 $prefix/share/emutracker/emutracker_gui.py "\$@"
LAUNCHER
    chmod 755 "$dest$prefix/bin/emutracker"
fi
