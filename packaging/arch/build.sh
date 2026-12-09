#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the Arch package on an Arch machine:   packaging/arch/build.sh
# then install it with:                       sudo pacman -U dist/emutracker-*-any.pkg.tar.zst
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/../.." && pwd)
version=$("$src/packaging/version.sh")
tarball=$("$src/packaging/source-tarball.sh")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cp "$tarball" "$work/"
sum=$(sha256sum "$tarball" | cut -d' ' -f1)
sed -e "s/^pkgver=.*/pkgver=$version/" -e "s/^sha256sums=.*/sha256sums=('$sum')/" \
    "$here/PKGBUILD" > "$work/PKGBUILD"
(cd "$work" && PKGDEST="$src/dist" makepkg -f --nodeps)
ls "$src/dist"/emutracker-"$version"-*-any.pkg.tar.*
