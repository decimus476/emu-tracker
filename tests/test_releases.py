# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Emu Tracker's own releases: the "New version" notice's list (T.app_releases) and the
release notes, which come from CHANGELOG.md (packaging/changelog.py, used by release.sh and
the release workflow).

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

spec = importlib.util.spec_from_file_location("changelog", ROOT / "packaging" / "changelog.py")
changelog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changelog)


def gh(tag, body="", draft=False, prerelease=False):
    """A release as GitHub's /releases list gives it."""
    return {"tag_name": tag, "html_url": f"https://github.com/o/r/releases/tag/{tag}", "body": body,
            "published_at": "2026-12-10T13:00:00Z", "draft": draft, "prerelease": prerelease}


class AppReleases(unittest.TestCase):
    def test_newer_published_releases_newest_first(self):
        data = [gh("v1.9.0"), gh("v1.11.0", "- B"), gh("v1.10.1", "- A"), gh("v1.12.0", draft=True),
                gh("v1.13.0-rc1", prerelease=True), gh("nightly"), "junk"]
        newer = T.app_releases(data, "1.10.0")
        self.assertEqual([r["version"] for r in newer], ["1.11.0", "1.10.1"])     # 1.10 < 1.11 as numbers
        self.assertEqual(newer[0], {"version": "1.11.0", "url": "https://github.com/o/r/releases/tag/v1.11.0",
                                    "date": "2026-12-10", "notes": "- B"})
        self.assertEqual([r["version"] for r in T.app_releases(data)], ["1.11.0", "1.10.1", "1.9.0"])
        self.assertEqual(T.app_releases({"message": "API rate limit exceeded"}, "1.0.0"), [])

    def test_markdown(self):
        md = T.app_releases_markdown(T.app_releases([gh("v1.11.0", "- B\r\n"), gh("v1.10.1", "- A")]))
        self.assertEqual(md, "## 1.11.0 (2026-12-10)\n\n- B\n\n## 1.10.1 (2026-12-10)\n\n- A")


class Changelog(unittest.TestCase):
    TEXT = ("# Changelog\n\nIntro.\n\n## Unreleased\n\n- New thing\n\n"
            "## 1.10.0 (2026-12-10)\n\n- Arch packages\n  **on** two lines\n\n"
            "## 1.9.0 (2026-12-09)\n\n- Follow tab\n- Files\nwindow\n\nEarlier versions: see the commit history.\n")

    def test_notes(self):
        self.assertEqual(changelog.notes(self.TEXT, "1.10.0"), "- Arch packages **on** two lines")
        self.assertEqual(changelog.notes(self.TEXT, "1.9.0"), "- Follow tab\n- Files window")    # not the footer
        self.assertEqual(changelog.notes(self.TEXT, "1.8.0"), "")

    def test_release(self):
        out = changelog.release(self.TEXT, "1.11.0", today="2026-12-20")
        self.assertIn("## 1.11.0 (2026-12-20)\n\n- New thing", out)
        self.assertNotIn("Unreleased", out)
        self.assertEqual(changelog.notes(out, "1.11.0"), "- New thing")
        with self.assertRaises(SystemExit):                    # nothing written for it yet
            changelog.release(out, "1.12.0")
        with self.assertRaises(SystemExit):                    # already released
            changelog.release(self.TEXT, "1.10.0")

    def test_this_version_has_notes(self):
        """The real CHANGELOG.md: this version's notes are there (the release workflow needs
        them), and so is an "Unreleased" section or this version's (release.sh needs one)."""
        text = changelog.FILE.read_text(encoding="utf-8")
        found = changelog.sections(text)
        self.assertTrue(changelog.notes(text, T.app_version()) or found.get("Unreleased"),
                        f"CHANGELOG.md has no notes for {T.app_version()} and nothing under Unreleased")


if __name__ == "__main__":
    unittest.main()
