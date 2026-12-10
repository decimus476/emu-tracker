#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Makes a release, all but the push:
#
#     packaging/release.sh 1.7.0
#
# 1. checks: on main, nothing uncommitted, the version is X.Y.Z and higher than now, no such tag
# 2. sets __version__ and stamps the emulator list with it (scripts/format_list.py --stamp)
# 3. CHANGELOG.md: "## Unreleased" becomes "## X.Y.Z (date)" (stops if nothing is written
#    there: the release's notes on GitHub and in the app come from it)
# 4. runs the unit tests (stops if any fail)
# 5. commits "Version X.Y.Z" and tags vX.Y.Z
# Then it prints the push command: pushing the tag makes GitHub build and publish the release.
# Undo before pushing:  git tag -d vX.Y.Z && git reset --hard HEAD~1
set -eu
cd "$(dirname "$0")/.."

VERSION_FILE=src/emutracker/__init__.py   # where __version__ is (packaging/version.sh reads it)

new=${1:-}
die() { echo "release.sh: $*" >&2; exit 1; }

echo "$new" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || die "give the new version as X.Y.Z, e.g. packaging/release.sh 1.7.0"
[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || die "not on the main branch"
git diff --quiet && git diff --cached --quiet || die "there are uncommitted changes - commit or stash them first"
git rev-parse -q --verify "refs/tags/v$new" >/dev/null && die "tag v$new already exists"

old=$(packaging/version.sh)
higher=$(python3 -c "import sys; t = lambda v: tuple(map(int, v.split('.'))); print(t(sys.argv[2]) > t(sys.argv[1]))" "$old" "$new")
[ "$higher" = True ] || die "$new isn't higher than the current version $old"

echo "== $old -> $new"
# Python, not `sed -i`: that writes a new file and copies the old one's permissions onto it,
# which fails on folders with access-control lists (and works differently on macOS).
python3 - "$VERSION_FILE" "$old" "$new" <<'PY'
import sys
path, old, new = sys.argv[1:]
text = open(path, encoding="utf-8").read()
line = f'__version__ = "{old}"'
if text.count(line) != 1:
    sys.exit(f"release.sh: expected one line {line} in {path}")
with open(path, "w", encoding="utf-8") as f:
    f.write(text.replace(line, f'__version__ = "{new}"'))
PY
[ "$(packaging/version.sh)" = "$new" ] || die "couldn't set the version in $VERSION_FILE"
python3 scripts/format_list.py --stamp "$new"
if ! python3 packaging/changelog.py release "$new"; then
    git checkout -- "$VERSION_FILE" definitions/emulators.json
    die "write what's new under \"## Unreleased\" in CHANGELOG.md first (nothing was changed)"
fi

echo "== Tests"
if ! python3 -m unittest discover -s tests; then
    git checkout -- "$VERSION_FILE" definitions/emulators.json CHANGELOG.md
    die "tests failed - nothing was committed (the version change was undone)"
fi

git add "$VERSION_FILE" definitions/emulators.json CHANGELOG.md
git commit -q -m "Version $new"
git tag "v$new"
echo
echo "Committed \"Version $new\" and tagged v$new. To publish:"
echo "    git push origin main && git push origin v$new"
