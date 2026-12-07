# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""HTTP: http_open, get_json, get_text."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request


# --------------------------------------------------------------------------
# HTTP helpers
# --------------------------------------------------------------------------
PLAIN_UA = "emutracker/1.0"
# Sites that answer browsers (anything with "Mozilla" in the user agent) with a web page
# instead of the file or data: SourceForge ("your download will start shortly") and
# git.ryujinx.app (an Anubis "making sure you're not a bot" check).
PLAIN_UA_HOSTS = ("sourceforge.net", "git.ryujinx.app")


def http_open(url, retries=2, timeout=20, plain_ua=False, extra_headers=None):
    """Open a URL with the right headers for the site, retrying once on network errors.
    Errors that a retry can't fix (401/403/404/416) are raised straight away."""
    headers = {"User-Agent": _common.UA}
    host = urllib.parse.urlsplit(url).netloc
    if plain_ua or any(host == h or host.endswith("." + h) for h in PLAIN_UA_HOSTS):
        headers["User-Agent"] = PLAIN_UA
    token = _common.GITHUB["token"]
    if "pj64-emu.com" in url:
        headers["Referer"] = "https://www.pj64-emu.com/public-releases"
    if "api.github.com" in url:
        headers["Accept"] = "application/vnd.github+json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
    headers.update(extra_headers or {})
    last = None
    for attempt in range(retries):
        print(f"    GET {url}" + (f" (retry {attempt})" if attempt else ""), flush=True)
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)
        except urllib.error.HTTPError as e:
            last = e
            print(f"    -> HTTP {e.code} {e.reason}", flush=True)
            if e.code in (401, 403, 404, 416):     # retrying won't help
                break
        except Exception as e:
            last = e
            print(f"    -> {type(e).__name__}: {e}", flush=True)
        time.sleep(2)
    raise last


def get_json(url):
    """Download and parse JSON (release APIs). If a site sends a web page instead - usually a
    bot check - try once more without a browser user agent, then give a clear error.
    """
    with http_open(url) as r:
        body = r.read()
    try:
        return json.loads(body)
    except ValueError:
        pass
    # A web page instead of JSON: usually a bot check. Try once more as a plain script.
    print("    (got a web page instead of data - retrying without a browser user agent)")
    with http_open(url, plain_ua=True) as r:
        body = r.read()
    try:
        return json.loads(body)
    except ValueError:
        title = re.search(rb"<title>(.*?)</title>", body, re.I | re.S)
        hint = f' ("{title.group(1).decode("utf-8", "replace").strip()}")' if title else ""
        raise RuntimeError(f"{urllib.parse.urlsplit(url).netloc} sent a web page{hint} instead of "
                           f"release data - the site may be blocking scripts or be down") from None


def get_text(url):
    """Download a page as text (for sources with no API: listings, download pages, feeds)."""
    with http_open(url) as r:
        return r.read().decode("utf-8", "replace")


from . import common as _common  # noqa: E402,F401  (used inside functions; imported last)
