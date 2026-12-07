# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The weekly list check (scripts/list_health.py): what counts as broken or for review, the
report, and the weeks-broken count it keeps in the issue. Offline: releases are made up.

Run from the project folder:  python3 -m unittest discover -s tests
"""
import _isolate  # noqa: F401  (first: throwaway settings folders)
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from emutracker import tracker as T  # noqa: E402

spec = importlib.util.spec_from_file_location("list_health", ROOT / "scripts" / "list_health.py")
LH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(LH)


def release(*files, date="2026-11-01"):
    """A made-up release: files as (name, os, extra)."""
    return T.Release("1.0", "k", [T.Asset(n, "u", os_, extra=extra) for n, os_, extra in files], date=date)


class Judge(unittest.TestCase):
    def test_healthy(self):
        rel = release(("emu-win64.zip", "Windows", ""), ("emu-src.tar.gz", "Other", "source"))
        self.assertEqual(LH.judge(rel), ([], []))         # an extra in "Other" is fine

    def test_no_files(self):
        broken, _ = LH.judge(release(("emu-src.tar.gz", "Other", "source")))
        self.assertIn("no files", broken[0])

    def test_main_file_in_other(self):
        broken, _ = LH.judge(release(("emu-win64.zip", "Windows", ""), ("emu-bsd.zip", "Other", "")))
        self.assertIn("`emu-bsd.zip`", broken[0])

    def test_quiet(self):
        _, review = LH.judge(release(("emu-win64.zip", "Windows", ""), date="2020-01-01"))
        self.assertIn("QUIET", review[0])


class Report(unittest.TestCase):
    def test_sections_and_retire_suggestion(self):
        results = [("emulator", "ok", "Fine", "1.0", [], []),
                   ("emulator", "gone", "Gone", "", ["the source fails: 404"], []),
                   ("tool", "old", "Old", "2.0", [], ["QUIET: no release for 3 years (last 2023-01-01)"])]
        text = LH.report(results, {"gone": 3}, 3)
        self.assertIn("**1 broken**", text)
        self.assertIn("## Broken", text)
        self.assertIn("broken 3 weeks in a row", text)
        self.assertIn("retire it?", text)                  # 3 weeks: suggested for retiring
        self.assertIn("**Old**", text.split("## For review")[1])
        self.assertNotIn("Fine", text)

    def test_all_good(self):
        self.assertIn("Everything passes.", LH.report([("emulator", "ok", "Fine", "1.0", [], [])], {}, 1))

    def test_weeks_kept_in_the_issue(self):
        issue = {"body": 'text\n<!-- list-health-state: {"weeks": {"gone": 2}} -->\n'}
        self.assertEqual(LH.previous_weeks(issue), {"gone": 2})
        self.assertEqual(LH.previous_weeks({"body": "no state here"}), {})
        self.assertEqual(LH.previous_weeks(None), {})


if __name__ == "__main__":
    unittest.main()
