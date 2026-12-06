#!/bin/sh
# Install Emu Tracker's files into a package root (used by the .deb, .rpm, Arch and Nix builds).
#
#   packaging/linux/install.sh DESTDIR [PREFIX]      PREFIX defaults to /usr
#
# Layout:  PREFIX/bin/emu-tracker                         launcher (skipped with NO_LAUNCHER=1)
#          PREFIX/share/emu-tracker/{emu_gui.py,emu_tracker.py,assets/}
#          PREFIX/share/applications/emu-tracker.desktop
#          PREFIX/share/icons/hicolor/<size>/apps/emu-tracker.png   (16 to 512 px)
set -eu
dest=$1
prefix=${2-/usr}
src=$(cd "$(dirname "$0")/../.." && pwd)
share="$dest$prefix/share"

install -Dm644 "$src/emu_gui.py"                      "$share/emu-tracker/emu_gui.py"
install -Dm644 "$src/emu_tracker.py"                  "$share/emu-tracker/emu_tracker.py"
install -Dm644 "$src/assets/emu-tracker.png"          "$share/emu-tracker/assets/emu-tracker.png"
install -Dm644 "$src/assets/trivia.txt"               "$share/emu-tracker/assets/trivia.txt"
install -Dm644 "$src/assets/fonts/RussoOne-Regular.ttf" "$share/emu-tracker/assets/fonts/RussoOne-Regular.ttf"
install -Dm644 "$src/assets/fonts/OFL.txt"            "$share/emu-tracker/assets/fonts/OFL.txt"
install -Dm644 "$src/packaging/linux/emu-tracker.desktop" "$share/applications/emu-tracker.desktop"
for icon in "$src"/assets/icons/*/emu-tracker.png; do
    size=$(basename "$(dirname "$icon")")
    install -Dm644 "$icon" "$share/icons/hicolor/$size/apps/emu-tracker.png"
done

if [ "${NO_LAUNCHER-}" != 1 ]; then
    mkdir -p "$dest$prefix/bin"
    cat > "$dest$prefix/bin/emu-tracker" <<LAUNCHER
#!/bin/sh
exec /usr/bin/env python3 $prefix/share/emu-tracker/emu_gui.py "\$@"
LAUNCHER
    chmod 755 "$dest$prefix/bin/emu-tracker"
fi
