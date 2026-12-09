#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build a native .deb (Architecture: all - pure Python, uses Debian's own PySide6).
# Needs: dpkg-deb (on NixOS: nix-shell -p dpkg --run packaging/deb/build.sh)
# Runs on: Debian 13 (trixie) or newer, Ubuntu 24.10 or newer - the first releases with PySide6.
# Output: dist/emutracker_<version>_all.deb
set -eu
[ "${SOURCE_DATE_EPOCH-}" = 315532800 ] && unset SOURCE_DATE_EPOCH   # nix-shell default (1980)
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/../.." && pwd)
version=$("$src/packaging/version.sh")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

sh "$src/packaging/linux/install.sh" "$work/root" /usr
mkdir -p "$work/root/DEBIAN" "$work/root/usr/share/doc/emutracker"
size=$(du -sk "$work/root/usr" | cut -f1)
cat > "$work/root/DEBIAN/control" <<CONTROL
Package: emutracker
Version: $version
Architecture: all
Maintainer: Emu Tracker maintainers <noreply@localhost>
Installed-Size: $size
Depends: python3 (>= 3.10), python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, ca-certificates
Recommends: 7zip, python3-py7zr
Provides: emu-tracker
Breaks: emu-tracker (<< 1.7.0)
Replaces: emu-tracker (<< 1.7.0)
Section: games
Priority: optional
Description: download emulator releases and archive old versions
 Emu Tracker downloads emulators and emulator front ends from their
 official release pages as they come out, and keeps an archive of older
 versions. It collects the download files; it doesn't install or update them.
 Retro, SNES-styled desktop app with a command-line mode (emutracker cli).
CONTROL
cat > "$work/root/usr/share/doc/emutracker/copyright" <<COPYRIGHT
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: emutracker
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
 See /usr/share/emutracker/assets/fonts/OFL.txt.
COPYRIGHT

mkdir -p "$src/dist"
dpkg-deb --root-owner-group -Zxz --build "$work/root" "$src/dist/emutracker_${version}_all.deb"
