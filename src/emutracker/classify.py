# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""Sorting files: extras, OS, Linux package type, CPU type; the picker's SETTINGS."""
import re


LINUX_FORMATS = ["appimage", "deb", "rpm", "arch", "flatpak", "archive"]
FORMATS_BEFORE_1_10 = ["appimage", "deb", "rpm", "flatpak", "archive"]        # before Arch packages
ARCH_PACKAGE_RE = re.compile(r"\.pkg\.tar(?:\.(?:zst|xz|gz|bz2))?$", re.I)     # pacman -U <file>


def saved_formats(saved, known=None):
    """A saved choice of Linux types (gui.json, selection.json, the web UI's settings) in
    today's terms. known: the types there were when it was saved (saved beside it; missing =
    saved before 1.10.0). Names this version doesn't know are dropped, and a type added since
    is added when the choice had every type there was then ("every type" stays every type;
    a choice narrowed down stays as it was)."""
    if not isinstance(saved, list):
        return []
    known = known if isinstance(known, list) else FORMATS_BEFORE_1_10
    out = {f for f in LINUX_FORMATS if f in saved}
    if all(f in saved for f in known):
        out |= {f for f in LINUX_FORMATS if f not in known}
    return [f for f in LINUX_FORMATS if f in out]


# Extra files: not the emulator itself, but worth keeping in an archive. Each category is
# opt-in (asked in the picker, saved in selection.json). They are saved in
# <Emulator>/<OS>/extras/<category folder>/; files with no OS go under Other/.
EXTRA_TYPES = ["libretro", "server", "aab", "source", "debug", "checksums", "unsorted"]
EXTRA_DIRS = {"libretro": "RetroArch cores", "server": "Servers", "aab": "Android app bundles",
              "source": "Source code", "debug": "Debug symbols", "checksums": "Checksums",
              "unsorted": "Unsorted",
              "cores": "RetroArch cores"}   # RetroArch's own cores bundle: not in EXTRA_TYPES,
                                            # chosen with the "retroarch_cores" setting
EXTRA_HELP = {"libretro": "libretro cores that emulators publish on their own release pages",
              "server": "multiplayer / room servers (incl. Docker images)",
              "aab": "Android App Bundles (.aab) - the Play Store upload format",
              "source": "source-code archives attached to a release",
              "debug": "debug symbols and debug builds (.pdb, .dSYM...)",
              "checksums": "checksum and signature files (SHA256SUMS, .sig, .asc...)",
              "unsorted": "anything else the script can't place under an OS"}
# First match wins. Checked before the OS, so e.g. a debug build for Windows is "debug".
EXTRA_RULES = [
    ("checksums", re.compile(r"sums(?:\.txt)?$|\.sha\d*(?:sum)?(?:\.txt)?$|\.sig$|\.asc$|\.sum$|\.md5$|\.minisig$"
                             r"|\.intoto\.jsonl$|\.sigstore(?:\.json)?$|attestation", re.I)),
    ("debug",     re.compile(r"symbols?|\.pdb$|(?<![a-z])pdbs?(?![a-z])|\.dsym|dsyms|debug", re.I)),
    ("source",    re.compile(r"(?<![a-z])source(?![a-z])|[-_.]src[-_.]|\.orig\.tar", re.I)),
    ("libretro",  re.compile(r"libretro|retroarch", re.I)),
    ("server",    re.compile(r"(?<![a-z])(?:room|server|dedicated)(?![a-z])|\.dockerimage$", re.I)),
    ("aab",       re.compile(r"\.aab$", re.I)),
]
# Files never downloaded: updater metadata, torrents, notes.
ALWAYS_SKIP_RE = re.compile(r"\.zsync$|\.torrent$|\.txt$|\.md$|\.blockmap$|\.ya?ml$|\.json$", re.I)


def extra_category(name):
    """Which extras category a filename belongs to (EXTRA_RULES, first match wins), or "" if it's a normal download."""
    return next((cat for cat, rx in EXTRA_RULES if rx.search(name)), "")


# --------------------------------------------------------------------------
# OS detection
# --------------------------------------------------------------------------
def detect_os(name, default=None):
    """Which OS a file is for, from its name, or `default` if the name doesn't say.
    The order matters: Android, iOS, macOS, Linux, then Windows (see the comments).
    """
    n = name.lower()
    if n.endswith((".apk", ".aab")) or "android" in n:
        return "Android"
    # iOS before Linux: jailbreak builds ship as ".deb" (e.g. ...iphoneos-arm.deb)
    if re.search(r"\.ipa$|iphoneos|(?<![a-z])ios(?![a-z])", n):
        return "iOS"
    # Builds for operating systems the app doesn't list (FreeBSD's .pkg isn't a Mac installer)
    if re.search(r"(?<![a-z])(?:free|open|net)?bsd(?![a-z])|freebsd|haiku", n):
        return None
    # macOS before Windows: "darwin" contains "win". "mac" must be a word of its own
    # (mac, macos, mac64, _mac.zip...) so names like "machine" don't count.
    if re.search(r"(?<![a-z])mac(?:os)?(?![a-z])|osx|darwin|cocoa|\.dmg$|\.pkg$", n):
        return "macOS"
    if re.search(r"linux|appimage|\.flatpak(ref)?$|\.deb$|\.rpm$|ubuntu|debian|fedora", n) \
            or ARCH_PACKAGE_RE.search(n):
        return "Linux"
    if re.search(r"win|\.exe$|\.msi$", n):
        return "Windows"
    return default


def linux_format(name):
    """Classify a Linux asset: appimage / deb / rpm / arch (Arch Linux packages) / flatpak /
    archive (tarballs etc.)."""
    n = name.lower()
    if n.endswith(".appimage"):
        return "appimage"
    if n.endswith(".deb"):
        return "deb"
    if n.endswith(".rpm"):
        return "rpm"
    if ARCH_PACKAGE_RE.search(n):
        return "arch"
    if n.endswith((".flatpak", ".flatpakref")):
        return "flatpak"
    return "archive"


# --------------------------------------------------------------------------
# Settings chosen in the picker (saved in selection.json; see run_picker)
# --------------------------------------------------------------------------
CPU_TYPES = ["x64", "arm64", "x86", "arm32"]
CPU_HELP = {"x64": "64-bit Intel / AMD - most PCs and Intel Macs",
            "arm64": "64-bit ARM - Apple Silicon Macs, Snapdragon PCs, Raspberry Pi 4/5",
            "x86": "32-bit Intel / AMD - old PCs",
            "arm32": "32-bit ARM - older Raspberry Pi and similar boards"}
SETTINGS = {"cpu": list(CPU_TYPES),   # CPU types to download (Windows / Linux / macOS only)
            "keep_archived": 0,       # old versions to keep in each _archive folder (0 = all)
            "unpack": False,          # unpack .zip/.7z/.tar downloads into a ready-to-run folder
            "extras": [],             # EXTRA_TYPES categories to download as well
            "retroarch_cores": False,  # RetroArch's all-cores bundle (its own question)
            "layout": "by_os",        # "by_os": <Emulator>/<OS>/file   "flat": <Emulator>/file
            "jobs": 3}                # files downloaded at the same time
LAYOUTS = {"by_os": "In OS folders   e.g. PCSX2/Windows/pcsx2-v2.4.0-windows-x64-Qt.7z",
           "flat":  "All together    e.g. PCSX2/pcsx2-v2.4.0-windows-x64-Qt.7z"}


def detect_cpu(name):
    """CPU type a filename is built for, 'universal' (macOS fat binary), or None if unknown.
    64-bit is tested first: names like 'win32-x64' and 'x86_64' are 64-bit."""
    n = name.lower()
    # Apple's own chips (Apple Silicon, M1...) are 64-bit ARM; Intel Macs are 64-bit
    if re.search(r"arm64|aarch64|armv8|apple[-_ ]?silicon|(?<![a-z0-9])m[1-9](?![a-z0-9])", n):
        return "arm64"
    if re.search(r"x86[_-]64|x64|amd64|win(?:dows)?64|linux64|64[-_]?bit|(?<![a-z])intel(?![a-z])", n):
        return "x64"
    if re.search(r"armhf|armv?7|armeabi|arm32|armel|(?<![a-z0-9])arm(?![a-z0-9])", n):
        return "arm32"
    if re.search(r"(?<![a-z0-9])(?:x86|i[3-6]86|ia32|win32|32[-_]?bit)(?![a-z0-9])", n):
        return "x86"
    if "universal" in n:
        return "universal"
    return None


def cpu_wanted(asset):
    """True if this file matches the chosen CPU types. Files with no CPU in the name,
    and Android / iOS files, always match."""
    if asset.os not in ("Windows", "Linux", "macOS"):
        return True
    cpu = detect_cpu(asset.name)
    if cpu is None:
        return True
    if cpu == "universal":
        return bool({"x64", "arm64"} & set(SETTINGS["cpu"]))
    return cpu in SETTINGS["cpu"]
