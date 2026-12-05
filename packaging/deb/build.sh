#!/bin/sh
# Build a native .deb (Architecture: all - pure Python, uses Debian's own PySide6).
# Needs: dpkg-deb (on NixOS: nix-shell -p dpkg --run packaging/deb/build.sh)
# Runs on: Debian 13 (trixie) or newer, Ubuntu 24.10 or newer - the first releases with PySide6.
# Output: dist/emu-tracker_<version>_all.deb
set -eu
[ "${SOURCE_DATE_EPOCH-}" = 315532800 ] && unset SOURCE_DATE_EPOCH   # nix-shell default (1980)
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/../.." && pwd)
version=$("$src/packaging/version.sh")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

sh "$src/packaging/linux/install.sh" "$work/root" /usr
mkdir -p "$work/root/DEBIAN" "$work/root/usr/share/doc/emu-tracker"
size=$(du -sk "$work/root/usr" | cut -f1)
cat > "$work/root/DEBIAN/control" <<CONTROL
Package: emu-tracker
Version: $version
Architecture: all
Maintainer: Emu Tracker maintainers <noreply@localhost>
Installed-Size: $size
Depends: python3 (>= 3.10), python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, ca-certificates
Recommends: python3-py7zr | 7zip
Section: games
Priority: optional
Description: download emulators and keep them up to date
 Emu Tracker downloads emulators and emulator front ends from their
 official release pages, keeps them up to date and archives old versions.
 Retro, SNES-styled desktop app with a command-line mode (emu-tracker cli).
CONTROL
cat > "$work/root/usr/share/doc/emu-tracker/copyright" <<COPYRIGHT
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: emu-tracker
Comment: Emulators and launchers downloaded by this tool are third-party software
 under their own licences; this tool is not affiliated with any of them.

Files: *
Copyright: 2026 The Emu Tracker authors
License: GPL-3.0+
 On Debian systems, the full text of the GNU General Public License version 3
 can be found in /usr/share/common-licenses/GPL-3.

Files: assets/fonts/*
Copyright: 2011-2012 Jovanny Lemonad, with Reserved Font Name "Russo"
License: OFL-1.1
 See /usr/share/emu-tracker/assets/fonts/OFL.txt.
COPYRIGHT

mkdir -p "$src/dist"
dpkg-deb --root-owner-group -Zxz --build "$work/root" "$src/dist/emu-tracker_${version}_all.deb"
