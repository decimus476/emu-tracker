#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""List health: check every entry in the emulator list without downloading anything.

    python3 scripts/list_health.py                 report to the terminal
    python3 scripts/list_health.py --only ares mame
    python3 scripts/list_health.py --issue         also update the "List health" issue on GitHub
                                                   (needs GITHUB_TOKEN and GITHUB_REPOSITORY)

Run weekly by .github/workflows/list-health.yml. What it reports (see docs/roadmap.md):

  Broken      the source fails; the newest release has no files; a main download is sorted
              into "Other" (a new file name the sorting rules don't know)
  For review  no release in 2 years (QUIET); the repository is archived; broken 3 weeks in a
              row (a candidate for retiring)

The issue is opened (or reopened) while anything is broken and closed when nothing is; the
review list is shown either way. How many weeks each entry has been broken is kept in the
issue itself, in a hidden comment, so nothing else needs storing.
"""
import argparse
import contextlib
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from emutracker import tracker as T  # noqa: E402

ISSUE_TITLE = "List health"
ISSUE_LABEL = "list-health"
STATE_RE = re.compile(r"<!-- list-health-state: (\{.*?\}) -->", re.S)
RETIRE_AFTER = 3             # weeks broken in a row before an entry is suggested for retiring


def entries():
    """(kind, key, definition) for every built-in entry that is still checked."""
    tables = [("emulator", T.EMULATORS)] + [(kind, side["table"]) for kind, side in T.SIDE_LISTS.items()]
    for kind, table in tables:
        for key, cfg in table.items():
            if not cfg.get("custom") and not cfg.get("retired"):
                yield kind, key, cfg


def judge(rel):
    """What's wrong with a release, as (broken, review) lists of short texts."""
    broken, review = [], []
    main = [a for a in rel.assets if not a.extra]
    if not main:
        broken.append("the newest release has no files to download")
    other = [a.name for a in main if a.os == "Other"]
    if other:
        broken.append("sorted into \"Other\": " + ", ".join(f"`{n}`" for n in other[:5])
                      + (f" and {len(other) - 5} more" if len(other) > 5 else ""))
    age = T.days_since(rel.date)
    if age is not None and age > T.INACTIVE_DAYS:
        review.append(f"QUIET: no release for {age // 365} years (last {rel.date})")
    return broken, review


def check(item):
    """Check one entry: (kind, key, name, version, broken, review)."""
    kind, key, cfg = item
    version, broken, review = "", [], []
    try:
        rel = T.fetch_release(cfg, False)
        if rel is None:
            broken.append("no release found")
        else:
            version = rel.version
            broken, review = judge(rel)
    except Exception as e:
        why = T.github_error(cfg.get("repo", ""), e) if isinstance(e, urllib.error.HTTPError) else e
        broken.append(f"the source fails: {why}")
    try:
        if T.project_archived(cfg):
            review.append("the repository is archived (no more releases)")
    except Exception:
        pass                                     # can't tell: not worth a report line
    return kind, key, cfg["name"], version, broken, review


def report(results, weeks, total):
    """The issue / terminal text."""
    titles = {"emulator": "emulator", "launcher": "launcher", "tool": "tool"}
    broken = [r for r in results if r[4]]
    review = [r for r in results if r[5] or weeks.get(r[1], 0) >= RETIRE_AFTER]
    lines = [f"Checked {total} entries: **{len(broken)} broken**, {len(review)} for review.", ""]
    if broken:
        lines += ["## Broken", ""]
        for kind, key, name, version, probs, _rev in sorted(broken, key=lambda r: r[2].lower()):
            streak = weeks.get(key, 1)
            lines.append(f"- **{name}** (`{key}`, {titles[kind]}"
                         + (f", {version}" if version else "") + ")"
                         + (f" – broken {streak} weeks in a row" if streak > 1 else ""))
            lines += [f"  - {p}" for p in probs]
        lines.append("")
    if review:
        lines += ["## For review", ""]
        for kind, key, name, _version, _probs, rev in sorted(review, key=lambda r: r[2].lower()):
            items = list(rev)
            if weeks.get(key, 0) >= RETIRE_AFTER:
                items.append(f"broken {weeks[key]} weeks in a row: retire it? (see the list rules)")
            lines.append(f"- **{name}** (`{key}`, {titles[kind]}): " + "; ".join(items))
        lines.append("")
    if not broken and not review:
        lines += ["Everything passes.", ""]
    lines.append("_Made by scripts/list_health.py (weekly, .github/workflows/list-health.yml). "
                 "The rules are in docs/roadmap.md._")
    return "\n".join(lines)


# ---------------------------------------------------------------------------- GitHub issue
def api(method, path, body=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "Accept": "application/vnd.github+json", "User-Agent": "emutracker-list-health"})
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read()
    return json.loads(text) if text else None


def find_issue():
    """The "List health" issue made by an earlier run, or None."""
    for issue in api("GET", f"/issues?state=all&labels={ISSUE_LABEL}&per_page=20") or []:
        if issue.get("title") == ISSUE_TITLE and "pull_request" not in issue:
            return issue
    return None


def previous_weeks(issue):
    """{key: weeks broken in a row} as of the last run."""
    m = STATE_RE.search((issue or {}).get("body") or "")
    try:
        return {k: int(v) for k, v in json.loads(m.group(1)).get("weeks", {}).items()} if m else {}
    except (ValueError, AttributeError):
        return {}


def update_issue(issue, body, any_broken):
    if issue is None:
        if not any_broken:
            return "nothing broken, no issue needed"
        with contextlib.suppress(urllib.error.HTTPError):       # 422: the label exists already
            api("POST", "/labels", {"name": ISSUE_LABEL, "color": "d93f0b",
                                    "description": "The weekly check of the emulator list"})
        new = api("POST", "/issues", {"title": ISSUE_TITLE, "body": body, "labels": [ISSUE_LABEL]})
        return f"opened issue #{new['number']}"
    state = "open" if any_broken else "closed"
    api("PATCH", f"/issues/{issue['number']}", {"body": body, "state": state})
    return f"{'updated' if state == issue['state'] else ('reopened' if any_broken else 'closed')} issue #{issue['number']}"


def main():
    ap = argparse.ArgumentParser(description="Check every entry in the emulator list (downloads nothing).")
    ap.add_argument("--only", nargs="+", metavar="KEY", help="check only these entries")
    ap.add_argument("--issue", action="store_true", help='update the "List health" issue on GitHub')
    ap.add_argument("--jobs", type=int, default=6, help="entries checked at once (default 6)")
    args = ap.parse_args()

    T.prefer_ipv4()
    T.GITHUB["token"] = os.environ.get("GITHUB_TOKEN", "")
    todo = [e for e in entries() if not args.only or e[1] in args.only]
    # the fetchers print a line per request: hidden for the whole batch (redirecting per
    # thread would mix up the threads' output, as sys.stdout is shared)
    with contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(args.jobs) as ex:
        results = list(ex.map(check, todo))

    issue = find_issue() if args.issue else None
    before = previous_weeks(issue)
    weeks = {r[1]: before.get(r[1], 0) + 1 for r in results if r[4]}
    body = report(results, weeks, len(todo))
    print(body)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("# List health\n\n" + body + "\n")
    if args.issue:
        body += f"\n<!-- list-health-state: {json.dumps({'weeks': weeks})} -->\n"
        print("\n" + update_issue(issue, body, any(r[4] for r in results)))


if __name__ == "__main__":
    main()
