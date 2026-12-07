# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""The app's project and version, this computer, best_for_this_pc."""
import os
import platform
import re
import sys
from pathlib import Path


# --------------------------------------------------------------------------
# The app's own project, this computer, networking (shared by the app and the CLI)
# --------------------------------------------------------------------------
APP_REPO = "decimus476/emu-tracker"   # GitHub repo: app releases + definitions/emulators.json
APP_VERSION = None                    # tests may set it; else the package's __version__


def app_version():
    """The app's version: __version__ in src/emutracker/__init__.py (the one place it's set)."""
    if APP_VERSION:
        return APP_VERSION
    from . import __version__
    return __version__


def app_repo():
    """The GitHub repository the app updates from (EMUTRACKER_REPO overrides it, for forks)."""
    return (os.environ.get("EMUTRACKER_REPO") or APP_REPO).strip()


def version_tuple(v):
    """A version as numbers, for comparing: "v1.10.2" -> (1, 10, 2)."""
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])


def prefer_ipv4():
    """Try IPv4 addresses before IPv6. Python (unlike browsers / curl) waits for each IPv6
    connection to time out before trying IPv4, so on networks that hand out an IPv6 route
    that doesn't actually work, every request stalls. IPv6 stays as the fallback."""
    import socket
    real = socket.getaddrinfo

    def getaddrinfo(*args, **kwargs):
        res = real(*args, **kwargs)
        return sorted(res, key=lambda r: r[0] != socket.AF_INET)
    socket.getaddrinfo = getaddrinfo


DEB_DISTROS = {"debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "raspbian", "kali", "neon",
               "deepin", "mx", "devuan", "pureos"}
RPM_DISTROS = {"fedora", "rhel", "centos", "rocky", "almalinux", "nobara", "ultramarine", "suse", "opensuse",
               "opensuse-leap", "opensuse-tumbleweed", "sles", "mageia", "openmandriva", "amzn"}


def linux_distro():
    """(name, native package type or None) from /etc/os-release, e.g. ("Ubuntu", "deb").
    Distros with no .deb / .rpm packages on release pages (Arch, NixOS...) give None."""
    info = {}
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                info[k.strip()] = v.strip().strip('"')
            break
        except OSError:
            continue
    ids = {info.get("ID", "").lower()} | set(info.get("ID_LIKE", "").lower().split())
    native = "deb" if ids & DEB_DISTROS else "rpm" if ids & RPM_DISTROS else None
    return info.get("NAME") or "Linux", native


def linux_order():
    """Linux package types to recommend, best first: your distro's own packages, then
    AppImage, Flatpak, archive - never another distro's packages (they won't install)."""
    native = linux_distro()[1]
    return ([native] if native else []) + ["appimage", "flatpak", "archive"]


def host_platform():
    """(OS, CPU type) of this computer, in tracker's terms."""
    os_name = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
    m = platform.machine().lower()
    if m in ("arm64", "aarch64"):
        cpu = "arm64"
    elif m in ("i386", "i686", "x86"):
        cpu = "x86"
    elif m.startswith("arm"):
        cpu = "arm32"
    else:
        cpu = "x64"
    return os_name, cpu


HOST_OS, HOST_CPU = host_platform()


def best_for_this_pc(rel):
    """The file of a release that fits this computer best, or None.

    Only builds that run here are considered. Among those, on Linux your distro's own
    package type comes first (see linux_order), then how well the CPU fits; on Windows
    portable builds beat installers. Debug / legacy / device-specific variants (Steam Deck...) lose ties."""
    order = linux_order()

    def cpu_fit(a):
        """2 = built for this CPU, 1 = probably (no CPU in the name), 0 = runs under
        emulation, None = won't run here."""
        cpu = _classify.detect_cpu(a.name)
        if HOST_OS == "Linux" and _classify.linux_format(a.name) == "flatpak":
            return 2                                     # Flatpak installs the right CPU build itself
        if cpu == HOST_CPU or (cpu == "universal" and HOST_OS == "macOS"):
            return 2
        if cpu is None:
            return 1                                     # usually the main (x64) build
        if HOST_OS == "macOS" and HOST_CPU == "arm64" and cpu == "x64":
            return 0                                     # Rosetta
        if HOST_OS == "Windows" and HOST_CPU in ("x64", "arm64") and cpu == "x86":
            return 0
        return None

    def key(a):
        """How good a file is for this computer, as a sortable tuple: package type, CPU fit,
        not an odd variant (debug, legacy, Steam Deck...), shorter name."""
        fit, n = cpu_fit(a), a.name.lower()
        if HOST_OS == "Linux":
            fmt = _classify.linux_format(a.name)
            kind = len(order) - order.index(fmt) if fmt in order else None
        elif HOST_OS == "Windows":
            kind = 2 if _unpack.archive_stem(a.name) else 1 if n.endswith(".exe") and not re.search(r"setup|install", n) else 0
        else:
            kind = 0
        odd = bool(re.search(r"debug|symbols|legacy|nogui|headless|(?<![a-z])cli(?![a-z])|sse2|qt5|-dev"
                             r"|steam-?deck|rog-?ally|handheld|(?<![a-z])deck(?![a-z])", n))
        # On a usual x64 PC a file without a CPU in its name is the x64 build, so your
        # package preference decides; elsewhere a confirmed CPU match comes first.
        first, second = (kind, fit) if HOST_CPU == "x64" else (fit, kind)
        return (first, second, not odd, -len(n))

    def usable(a):
        if a.os != HOST_OS or a.extra or cpu_fit(a) is None:
            return False
        return HOST_OS != "Linux" or _classify.linux_format(a.name) in order   # e.g. no .rpm on Ubuntu
    cands = [a for a in rel.assets if usable(a)]
    return max(cands, key=key) if cands else None


from . import classify as _classify, unpack as _unpack  # noqa: E402,F401  (used inside functions; imported last)
