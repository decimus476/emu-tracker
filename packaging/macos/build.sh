#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the macOS app (UNTESTED until it runs on a Mac / GitHub Actions).
# Run from the project folder on a Mac with Python 3.12 (python.org or Homebrew):
#   sh packaging/macos/build.sh
# Output: dist/Emu_Tracker-<version>-macos-<arch>.dmg  (builds for the Mac's own CPU type)
set -eu
version=$(sh packaging/version.sh)
arch=$(uname -m)
python3 -m venv build/venv
. build/venv/bin/activate
pip install --upgrade pip
pip install -r packaging/pyinstaller/requirements.txt

# .icns from the PNG (sips / iconutil come with macOS)
iconset=build/emutracker.iconset
mkdir -p "$iconset"
for s in 16 32 64 128 256 512; do
    sips -z $s $s assets/emutracker.png --out "$iconset/icon_${s}x${s}.png" >/dev/null
done
iconutil -c icns "$iconset" -o assets/emutracker.icns

pyinstaller --noconfirm --distpath build/dist --workpath build/work packaging/pyinstaller/emutracker.spec
cp LICENSE "build/dist/Emu Tracker.app/Contents/Resources/LICENSE"
mkdir -p dist
# hdiutil sometimes fails with "Resource busy" right after a build (macOS services such as
# XProtect / Spotlight are still looking at the new app - common on GitHub's Mac runners).
# Trying again a little later works, so try up to 5 times.
dmg="dist/Emu_Tracker-$version-macos-$arch.dmg"
tries=0
until hdiutil create -volname "Emu Tracker" -srcfolder "build/dist/Emu Tracker.app" -ov -format UDZO "$dmg"; do
    tries=$((tries + 1))
    if [ "$tries" -ge 5 ]; then
        echo "hdiutil failed $tries times - giving up" >&2
        exit 1
    fi
    echo "hdiutil failed (try $tries of 5) - trying again in $((tries * 10)) seconds"
    sleep $((tries * 10))
done
echo "Built $dmg"
