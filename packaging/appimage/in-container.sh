#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs inside ubuntu:22.04 (started by build.sh). Do not run on your own system.
set -eu
APPIMAGETOOL=https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage
version=$(sh /src/packaging/version.sh)
export DEBIAN_FRONTEND=noninteractive

echo "== installing build tools"
rm -f /etc/apt/apt.conf.d/docker-clean          # keep .debs in the mounted cache
apt-get update -qq
# Python + the system libraries Qt's plugins link to (so PyInstaller can find and bundle them)
apt-get install -y -qq --no-install-recommends python3 python3-venv libpython3.10 binutils file wget ca-certificates desktop-file-utils \
    libglib2.0-0 libgl1 libegl1 libfontconfig1 libfreetype6 libdbus-1-3 libxkbcommon0 \
    libxkbcommon-x11-0 libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
    libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 \
    libwayland-client0 libwayland-cursor0 libwayland-egl1 >/dev/null

python3 -m venv /opt/venv
. /opt/venv/bin/activate
pip install -q --upgrade pip
pip install -q -r /src/packaging/pyinstaller/requirements.txt

echo "== PyInstaller"
pyinstaller --noconfirm --log-level WARN --distpath /build/dist --workpath /build/work \
    /src/packaging/pyinstaller/emutracker.spec

echo "== AppDir"
appdir=/build/AppDir
mkdir -p "$appdir/usr/lib"
cp -a /build/dist/emutracker "$appdir/usr/lib/emutracker"
install -Dm644 /src/packaging/linux/emutracker.desktop "$appdir/usr/share/applications/emutracker.desktop"
install -Dm644 /src/assets/emutracker.png "$appdir/usr/share/icons/hicolor/512x512/apps/emutracker.png"
cp /src/packaging/linux/emutracker.desktop "$appdir/emutracker.desktop"
cp /src/assets/emutracker.png "$appdir/emutracker.png"
cp /src/assets/emutracker.png "$appdir/.DirIcon"
# licences of the bundled Qt / PySide6 (LGPL-3.0)
mkdir -p "$appdir/usr/share/licenses/emutracker"
cp /src/LICENSE "$appdir/usr/share/licenses/emutracker/LICENSE"
cp -r /opt/venv/lib/python3*/site-packages/pyside6_essentials-*.dist-info/LICENSES* \
      /opt/venv/lib/python3*/site-packages/shiboken6-*.dist-info/LICENSES* \
      "$appdir/usr/share/licenses/emutracker/" 2>/dev/null || true
cat > "$appdir/AppRun" <<'APPRUN'
#!/bin/sh
HERE=$(dirname "$(readlink -f "$0")")
exec "$HERE/usr/lib/emutracker/emutracker" "$@"
APPRUN
chmod 755 "$appdir/AppRun"

echo "== appimagetool"
wget -q -O /build/appimagetool "$APPIMAGETOOL"
chmod +x /build/appimagetool
out="/src/dist/Emu_Tracker-$version-x86_64.AppImage"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 /build/appimagetool --no-appstream "$appdir" "$out"
chmod 755 "$out"
