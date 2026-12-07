#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Tidy definitions/emulators.json – the emulator list – into its standard layout:

    python3 scripts/format_list.py                 rewrite the file in the standard layout
    python3 scripts/format_list.py --stamp 1.7.0   ... and set "app_version" (packaging/release.sh)
    python3 scripts/format_list.py --check         only say whether the file is in the layout

The layout: one setting per line, lists on one line, entries in the order they're written.
Edit the file by hand, then run this (the tests fail if it hasn't been run).
"""
import argparse
import json
import sys
from pathlib import Path

LIST = Path(__file__).resolve().parent.parent / "definitions" / "emulators.json"
SECTIONS = ("emulators", "launchers", "tools")


def one_line(value):
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def format_list(data):
    """The standard text of an emulator list (a dict)."""
    out = ["{"]
    top = list(data.items())
    for i, (key, value) in enumerate(top):
        comma = "," if i < len(top) - 1 else ""
        if isinstance(value, dict) and value and (key == "systems" or key in SECTIONS):
            out.append(f"  {one_line(key)}: {{")
            items = list(value.items())
            for j, (k, v) in enumerate(items):
                c = "," if j < len(items) - 1 else ""
                if key == "systems":
                    out.append(f"    {one_line(k)}: {one_line(v)}{c}")
                else:
                    out.append(f"    {one_line(k)}: {{")
                    fields = list(v.items())
                    for n, (fk, fv) in enumerate(fields):
                        out.append(f"      {one_line(fk)}: {one_line(fv)}" + ("," if n < len(fields) - 1 else ""))
                    out.append(f"    }}{c}")
            out.append(f"  }}{comma}")
        else:
            out.append(f"  {one_line(key)}: {one_line(value)}{comma}")
    out.append("}")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Tidy definitions/emulators.json into its standard layout.")
    ap.add_argument("--stamp", metavar="X.Y.Z", help='also set "app_version"')
    ap.add_argument("--check", action="store_true", help="only check the layout (exit 1 if it isn't)")
    args = ap.parse_args()
    text = LIST.read_text(encoding="utf-8")
    data = json.loads(text)
    if args.stamp:
        data["app_version"] = args.stamp
    tidy = format_list(data)
    if args.check:
        if tidy != text:
            sys.exit(f"{LIST} isn't in the standard layout - run python3 scripts/format_list.py")
        print("ok")
        return
    LIST.write_text(tidy, encoding="utf-8")
    print(f"wrote {LIST}: " + ", ".join(f"{len(data.get(s, {}))} {s}" for s in SECTIONS))


if __name__ == "__main__":
    main()
