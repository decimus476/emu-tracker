#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build a portable AppImage inside an Ubuntu 22.04 container (old glibc = runs on most distros).
#   packaging/appimage/build.sh            needs podman (or docker: CONTAINER=docker)
# Output: dist/Emu_Tracker-<version>-x86_64.AppImage
# pip downloads are cached in ~/.cache/emutracker-build so rebuilds don't re-download Qt.
set -eu
src=$(cd "$(dirname "$0")/../.." && pwd)
engine=${CONTAINER:-podman}
cache="${XDG_CACHE_HOME:-$HOME/.cache}/emutracker-build"
mkdir -p "$src/dist" "$cache/pip" "$cache/apt"
"$engine" run --rm \
    -v "$src:/src:Z" -v "$cache/pip:/root/.cache/pip:Z" -v "$cache/apt:/var/cache/apt/archives:Z" \
    docker.io/library/ubuntu:22.04 sh /src/packaging/appimage/in-container.sh
ls -la "$src"/dist/*.AppImage
