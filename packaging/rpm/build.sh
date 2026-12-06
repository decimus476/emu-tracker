#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build a native .rpm (noarch - pure Python, uses the distro's own PySide6) in a Fedora container.
#   packaging/rpm/build.sh            needs podman (or docker: CONTAINER=docker)
# Runs on: Fedora 39+, openSUSE Tumbleweed / Leap 16 (anything that packages PySide6).
# Output: dist/emu-tracker-<version>-1.noarch.rpm
set -eu
src=$(cd "$(dirname "$0")/../.." && pwd)
engine=${CONTAINER:-podman}
version=$("$src/packaging/version.sh")
tarball=$("$src/packaging/source-tarball.sh")
"$engine" run --rm -v "$src:/src:Z" docker.io/library/fedora:latest sh -euc "
    dnf -q -y install rpm-build desktop-file-utils >/dev/null 2>&1
    mkdir -p /work/SOURCES
    cp '/src/dist/$(basename "$tarball")' /work/SOURCES/
    rpmbuild -bb --quiet --define '_topdir /work' --define 'dist %{nil}' \
        --define 'app_version $version' /src/packaging/rpm/emu-tracker.spec
    cp /work/RPMS/noarch/*.rpm /src/dist/"
ls -la "$src"/dist/emu-tracker-"$version"-*.noarch.rpm
