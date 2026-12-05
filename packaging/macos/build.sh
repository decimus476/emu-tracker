#!/bin/sh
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
iconset=build/emu-tracker.iconset
mkdir -p "$iconset"
for s in 16 32 64 128 256 512; do
    sips -z $s $s assets/emu-tracker.png --out "$iconset/icon_${s}x${s}.png" >/dev/null
done
iconutil -c icns "$iconset" -o assets/emu-tracker.icns

pyinstaller --noconfirm --distpath build/dist --workpath build/work packaging/pyinstaller/emu-tracker.spec
cp LICENSE "build/dist/Emu Tracker.app/Contents/Resources/LICENSE"
mkdir -p dist
hdiutil create -volname "Emu Tracker" -srcfolder "build/dist/Emu Tracker.app" -ov -format UDZO \
    "dist/Emu_Tracker-$version-macos-$arch.dmg"
echo "Built dist/Emu_Tracker-$version-macos-$arch.dmg"
