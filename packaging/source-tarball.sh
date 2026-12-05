#!/bin/sh
# Make dist/emu-tracker-<version>.tar.gz from the working tree (what the Arch PKGBUILD builds from).
set -eu
src=$(cd "$(dirname "$0")/.." && pwd)
version=$("$src/packaging/version.sh")
mkdir -p "$src/dist"
out="$src/dist/emu-tracker-$version.tar.gz"
tar -C "$src" --transform "s,^,emu-tracker-$version/," --exclude='__pycache__' \
    -czf "$out" emu_gui.py emu_tracker.py assets packaging flake.nix LICENSE README.md
echo "$out"
