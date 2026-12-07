#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
# Emu Tracker is free software under the GNU General Public License, version 3 or later;
# it comes with NO WARRANTY. See the LICENSE file for details.
"""
emutracker.py - download emulators (and launchers / frontends, and tools)
from their official release pages, keep them up to date, and build an archive of every version.

Requires Python 3.9+ and nothing else. Optional: py7zr (pip install py7zr) or 7-Zip,
to unpack / check .7z files.


QUICK START
    python emutracker.py              first run: asks for a GitHub token (optional),
                                       then which emulators, OSes etc. you want; then downloads
    python emutracker.py              later runs: download anything new
    python emutracker.py --select     change your choices
    python emutracker.py --check      dry run: show what's new, download nothing
    python emutracker.py --list       show what you have
    python emutracker.py --verify     check every downloaded / archived file is intact
    python emutracker.py --usage      how much space each emulator uses
    README.txt (written into the emulators folder) lists every command and option.


FOLDERS IT CREATES (in the download folder you choose)

    emulators/
      README.txt          what the script does + every command
      emulators.txt       your emulators, launchers and tools: versions, OSes, systems
      selection.json      your saved choices (emulators, OSes, CPU types, unpacking...)
      emutracker.log      what each run downloaded / archived / deleted / failed on
      source_status.json  when each download source last worked / how often it failed
      .emutracker.lock    lets only one copy (app or command line) update at a time
      PCSX2/
        manifest.json     what the script saved here (release, SHA-256 of each file...)
        Windows/          pcsx2-v2.4.0-windows-x64-Qt.7z
          _archive/       older versions (if you archive them) + checksums.sha256
          extras/<type>/  extra files you chose (source code, debug symbols...)
        Linux/  macOS/ ...
    launchers/            launchers / frontends, laid out the same way
      ES-DE/ ...
    tools/                tools (ROM managers, converters...), laid out the same way
      Igir/ ...


HOW IT WORKS (one run)

  1. main() reads the command line and selection.json, asks any questions that are due
     (GitHub token first, then the picker or settings added since your last run), and
     works out this run's settings.
  2. run_once() (holding COLLECTION_LOCK, so only one copy works at a time) goes through
     each selected emulator, launcher and tool and calls process(),
     which does the real work for one of them:
       a. A fetcher (FETCHERS, chosen by the entry's "source") asks the project's
          download site for its latest release: GitHub, Forgejo, GitLab, SourceForge,
          the libretro buildbot, nightly.link, or a site-specific page.
       b. Each file is classified: which OS (detect_os), CPU type (detect_cpu), Linux
          package type (linux_format), or "extra" category (source code, debug
          symbols...). Your choices decide which files are wanted (choose_files;
          --explain shows each file's classification and the decision).
       c. Wanted files are compared with manifest.json: a file is only downloaded if
          it's new or changed (each file's "sig" identifies the exact upload).
       d. Downloads run a few at a time (download_part): they resume after a dropped
          connection, and are verified before use - not a web page, full size, the
          host's checksum, archive opens. The SHA-256 is recorded.
       e. When all of a release's files have arrived, the files they replace are moved
          to _archive/ (or deleted, if you chose that), and the manifest is saved.
          Old files are only retired in the OS folders / package types that were
          updated, so e.g. a Windows-only run never touches your Linux files.
  3. Each source's success or failure is recorded (source_status.json); sources that
     keep failing are flagged. emulators.txt and README.txt are rewritten.


ADDING AN EMULATOR
  Add an entry to EMULATORS (or LAUNCHERS / TOOLS) below. For a project that publishes on
  GitHub, this is usually enough:
      "myemu": {"name": "MyEmu", "source": "github", "repo": "owner/repo",
                "systems": [SNES]},
  The comments above EMULATORS list the other keys (exclude, default_os, tag...).


CODE MAP (sections, in order)
  Settings and tables  GitHub token file, system names, EMULATORS, LAUNCHERS, TOOLS,
                       the folder layout (folder_of, SIDE_LISTS), extras rules
  Data types           Asset, Release
  HTTP helpers         http_open / get_json / get_text, user agents, the GitHub token,
                       write_safely (every JSON file the script saves)
  App and this PC      APP_REPO, app_version, prefer_ipv4, linux_distro, best_for_this_pc
                       (shared with the app; --this-pc)
  OS detection         detect_os, linux_format, detect_cpu, cpu_wanted
  Picker settings      SETTINGS, CPU types, folder layouts
  Log file             setup_log
  Sources              one fetch_* function per kind of download site -> FETCHERS;
                       release notes, project_page, project_archived, release_page
  Online list          definitions as data: validate / apply, check_online (daily)
  Custom entries       custom_emulators.json (and _launchers / _tools), add_custom_emulator
                       (--add-github / --add-link [--add-as launcher|tool])
  Download / files     download_part (resume + verify), archive_or_delete, checksums.sha256,
                       disk space, folder_usage / trim_archives / show_usage (--usage, --trim)
  Progress bars        Progress (live bars while downloading)
  Unpacking            unpack, extract_archive, test_archive, child_env (other programs)
  Manifest             load/save (+ the folder's checksums.sha256), file_group, relayout
  Old-version policy   resolve_prune (ask / archive / delete)
  Main logic           choose_files (which files are wanted), process() - one emulator, step by step
  --verify             verify_all
  Source health        record_status, failing_sources, report_failing, --list
  Your selection       load/save selection.json, and every picker question
  Reference files      emulators.txt, README.txt
  Folder layout        is_emulators_folder, emulators_folder, upgrade_layout (pre-1.3.0 setups)
  One copy at a time   COLLECTION_LOCK / FolderBusy (.emutracker.lock)
  Entry point          the CLI: add_custom_from_cli, explain (--explain), run_jobs, run_once, main
"""

import argparse
import contextlib
import errno
import hashlib
import http.client
import io
import json
import logging
import logging.handlers
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# GitHub token (optional): raises GitHub's limit from 60 checks an hour to 5,000.
# It is kept in the app's settings folder (token_file()), never in the download folder.
TOKEN_FILE = "github_token.txt"
GITHUB = {"token": "", "source": ""}      # filled in by load_github_token()

UA = "Mozilla/5.0 (compatible; emutracker/1.0)"
ALL_OSES = ["Windows", "Linux", "macOS", "Android", "iOS"]

# --------------------------------------------------------------------------
# System names (used in emulators.txt)
# --------------------------------------------------------------------------
NES, SNES, N64 = "Nintendo NES / Famicom", "Nintendo SNES / Super Famicom", "Nintendo 64"
GB, GBC, GBA = "Nintendo Game Boy", "Nintendo Game Boy Color", "Nintendo Game Boy Advance"
NDS, N3DS, VB = "Nintendo DS", "Nintendo 3DS", "Nintendo Virtual Boy"
GCN, WII, WIIU, SWITCH = "Nintendo GameCube", "Nintendo Wii", "Nintendo Wii U", "Nintendo Switch"
SG1000, SMS, GG = "Sega SG-1000", "Sega Master System", "Sega Game Gear"
MD, SCD, S32X, PICO = "Sega Mega Drive / Genesis", "Sega CD / Mega-CD", "Sega 32X", "Sega Pico"
SAT, STV, DC = "Sega Saturn", "Sega ST-V (arcade)", "Sega Dreamcast"
NAOMI, NAOMI2, AW = "Sega NAOMI (arcade)", "Sega NAOMI 2 (arcade)", "Sammy Atomiswave (arcade)"
PCE, PCECD, PCFX = "NEC PC Engine / TurboGrafx-16", "NEC PC Engine CD / TurboGrafx-CD", "NEC PC-FX"
WS, WSC = "Bandai WonderSwan", "Bandai WonderSwan Color"
NGP, NGPC = "SNK Neo Geo Pocket", "SNK Neo Geo Pocket Color"
LYNX, JAG, APPLE2 = "Atari Lynx", "Atari Jaguar", "Apple II"
PS1, PS2, PS3 = "Sony PlayStation", "Sony PlayStation 2", "Sony PlayStation 3"
PSP, VITA = "Sony PSP", "Sony PlayStation Vita"
XBOX, X360 = "Microsoft Xbox", "Microsoft Xbox 360"
PS4, PS5 = "Sony PlayStation 4", "Sony PlayStation 5"
SGX, ATARI2600, COLECO = "NEC SuperGrafx", "Atari 2600", "ColecoVision"
MSX, NEOGEO, ZX = "MSX / MSX2", "SNK Neo Geo (AES / MVS)", "Sinclair ZX Spectrum"
ATARI7800, ATARI5200, ATARI8 = "Atari 7800", "Atari 5200", "Atari 8-bit computers (400/800/XL/XE)"
C64, C128, VIC20, PET, PLUS4 = ("Commodore 64", "Commodore 128", "Commodore VIC-20", "Commodore PET",
                                "Commodore Plus/4 / C16")
ARCADE, CPS = "Arcade (many boards)", "Capcom CPS-1 / CPS-2 / CPS-3 (arcade)"
DOS, INTV = "MS-DOS PC", "Mattel Intellivision"
AMIGA, PC_VINTAGE = "Commodore Amiga", "IBM PC compatibles (vintage hardware)"
MODEL3, FLASH = "Sega Model 3 (arcade)", "Adobe Flash"
LIBRETRO_SYSTEMS = "Many systems (through libretro cores)"

# --------------------------------------------------------------------------
# Emulator definitions - add your own here.
#   source:     github | forgejo | gitlab | sourceforge | static | page | dolphin | pj64 | mednafen
#               | redream | yabause | retroarch
#   retired:    reason text - the emulator has no download source any more; it stays in the
#               list (existing downloads are kept) but is not checked. Delete the key to revive it.
#   systems:    list of systems it emulates (written to emulators.txt)
#   Optional keys: repos (several GitHub repos), nightly_repo, fallback_repo, tag (pin a
#   rolling release tag), exclude (regex of filenames to skip), default_os, flathub (app id),
#   note (shown in emulators.txt)
#   default_os: OS to assume when a filename gives no hint
# --------------------------------------------------------------------------
EMULATORS = {
    # --- Nintendo ---
    "dolphin":     {"name": "Dolphin",     "source": "dolphin",
                    "flathub": "org.DolphinEmu.dolphin-emu",
                    "systems": [GCN, WII]},
    "snes9x":      {"name": "Snes9x",      "source": "github", "repo": "snes9xgit/snes9x",
                    "flathub": "com.snes9x.Snes9x",
                    "systems": [SNES]},
    "project64":   {"name": "Project64",   "source": "pj64",   # pj64-emu.com, Windows only
                    "systems": [N64]},
    "mgba":        {"name": "mGBA",        "source": "github", "repo": "mgba-emu/mgba",
                    "flathub": "io.mgba.mGBA",
                    "systems": [GBA, GB, GBC]},
    # SameBoy (Game Boy / Game Boy Color): GitHub ships Windows, macOS and iOS builds.
    # Linux users build from source.
    "sameboy":     {"name": "SameBoy", "icon": "https://raw.githubusercontent.com/LIJI32/SameBoy/HEAD/FreeDesktop/AppIcon/256x256.png",     "source": "github", "repo": "LIJI32/SameBoy",
                    "systems": [GB, GBC]},
    "nestopia":    {"name": "Nestopia", "icon": "https://raw.githubusercontent.com/0ldsk00l/nestopia/HEAD/source/win32/resource/application.ico",    "source": "github", "repo": "0ldsk00l/nestopia",
                    "systems": [NES]},
    "mesen":       {"name": "Mesen", "icon": "https://raw.githubusercontent.com/SourMesen/Mesen2/HEAD/Linux/appimage/Mesen.48x48.png",       "source": "github", "repo": "SourMesen/Mesen2",
                    "systems": [NES, SNES, GB, GBC, GBA, PCE, PCECD, SG1000, SMS, GG, WS, WSC]},
    "bsnes":       {"name": "bsnes", "icon": "https://raw.githubusercontent.com/bsnes-emu/bsnes/HEAD/bsnes/target-bsnes/resource/bsnes.png",       "source": "github", "repo": "bsnes-emu/bsnes",
                    "tag": "nightly",              # only publishes a rolling 'nightly' release
                    "systems": [SNES]},
    "mesence":     {"name": "MesenCE", "icon": "https://raw.githubusercontent.com/nesdev-org/MesenCE/HEAD/Linux/appimage/Mesen.48x48.png",     "source": "github", "repo": "nesdev-org/MesenCE",
                    "systems": [NES, SNES, GB, GBC, GBA, PCE, PCECD, SG1000, SMS, GG, WS, WSC],
                    "note": "community fork of Mesen"},
    "rmg":         {"name": "RMG",         "source": "github", "repo": "Rosalie241/RMG",
                    "flathub": "com.github.Rosalie241.RMG",
                    "systems": [N64]},
    "picodrive":   {"name": "PicoDrive", "icon": "https://raw.githubusercontent.com/notaz/picodrive/HEAD/platform/pandora/PicoDrive.png",   "source": "github", "repo": "notaz/picodrive",
                    "systems": [MD, SCD, S32X, SMS, GG, SG1000, PICO]},
    "mednafen":    {"name": "Mednafen",    "source": "mednafen",   # mednafen.github.io (Windows only)
                    "systems": [NES, SNES, GB, GBC, GBA, VB, SMS, GG, MD, SAT, PS1,
                                PCE, PCECD, PCFX, WS, WSC, NGP, NGPC, LYNX, APPLE2]},
    "yabause":     {"name": "Yabause",     "source": "yabause",    # download.tuxfamily.org
                    "systems": [SAT]},
    # --- Static downloads (no release API): links hosted on retrocdn.net ---
    "kega_fusion":     {"name": "Kega Fusion", "source": "static", "version": "3.64", "urls": [
        {"url": "https://retrocdn.net/images/6/6c/Fusion364.7z", "os": "Windows"},
        {"url": "https://retrocdn.net/images/8/8a/Fusion363i.7z", "os": "macOS"},
        {"url": "https://retrocdn.net/images/2/21/Fusion363x.tar.gz", "os": "Linux"},
        {"url": "https://retrocdn.net/images/c/ca/Kega-fusion_3.63-2_i386.deb", "os": "Linux"},
    ], "systems": [SG1000, SMS, GG, MD, SCD, S32X]},
    "genesis_plus_gx": {"name": "Genesis Plus GX", "source": "static", "version": "1.7.5RC1", "urls": [
        {"url": "https://retrocdn.net/images/c/cc/GenesisPlusGX_v1.7.5RC1.7z", "os": "Windows"},
    ], "systems": [SG1000, SMS, GG, MD, SCD, PICO]},
    "uoyabause":       {"name": "uoYabause", "source": "static", "urls": [
        {"url": "https://retrocdn.net/images/d/d2/UoYabause_Win.7z", "os": "Windows"},
        {"url": "https://retrocdn.net/images/d/d3/UoYabause_iOS.7z", "os": "iOS"},
    ], "systems": [SAT]},
    "ssf":             {"name": "SSF", "icon": "", "source": "github", "repo": "shimazzz/SEGASaturnEmulator-SSF",
                        "tags": ["PreviewVer", "AndroidVer"],
                        "tag_os": {"PreviewVer": "Windows", "AndroidVer": "Android"},
                        "systems": [SAT, STV]},
    "virtual_jaguar":  {"name": "Virtual Jaguar Rx", "icon": "https://raw.githubusercontent.com/djipi/Virtual-Jaguar-Rx/HEAD/res/vj-icon.png", "source": "github", "repo": "djipi/Virtual-Jaguar-Rx",
                        "systems": [JAG]},
    "flycast":     {"name": "Flycast",     "source": "github", "repo": "flyinghead/flycast",
                    "flathub": "org.flycast.Flycast",
                    "systems": [DC, NAOMI, NAOMI2, AW]},
    "redream":     {"name": "Redream",     "source": "redream",    # stable = old v1.5.0; --nightly = dev builds
                    "systems": [DC]},
    "azaharplus":  {"name": "AzaharPlus", "icon": "https://raw.githubusercontent.com/AzaharPlus/AzaharPlus/HEAD/dist/doc-icon.png",  "source": "github", "repo": "AzaharPlus/AzaharPlus",
                    "systems": [N3DS]},
    "melonds":     {"name": "melonDS",     "source": "github", "repo": "melonDS-emu/melonDS",
                    "flathub": "net.kuribo64.melonDS",
                    "systems": [NDS]},
    "azahar":      {"name": "Azahar",      "source": "github", "repo": "azahar-emu/azahar",
                    "flathub": "org.azahar_emu.Azahar",
                    "systems": [N3DS]},
    "cemu":        {"name": "Cemu",        "source": "github", "repo": "cemu-project/Cemu",
                    "flathub": "info.cemu.Cemu",
                    "systems": [WIIU]},
    "eden":        {"name": "Eden",        "source": "forgejo", "host": "https://git.eden-emu.dev",
                    "repo": "eden-emu/eden", "nightly_repo": "eden-ci/nightly",
                    "flathub": "dev.eden_emu.eden",
                    "systems": [SWITCH]},
    "ryubing":     {"name": "Ryubing",     "source": "forgejo", "host": "https://git.ryujinx.app",
                    "repo": "projects/Ryubing", "flathub": "io.github.ryubing.Ryujinx",
                    "systems": [SWITCH]},
    # --- Sony ---
    "duckstation": {"name": "DuckStation", "icon": "https://raw.githubusercontent.com/stenzek/duckstation/HEAD/scripts/appimage/org.duckstation.DuckStation.png", "source": "github", "repo": "stenzek/duckstation",
                    "systems": [PS1]},
    "pcsx2":       {"name": "PCSX2",       "source": "github", "repo": "PCSX2/pcsx2",
                    "flathub": "net.pcsx2.PCSX2",
                    "systems": [PS2]},
    "rpcs3":       {"name": "RPCS3",       "source": "github",
                    "repos": ["RPCS3/rpcs3-binaries-win", "RPCS3/rpcs3-binaries-linux",
                              "RPCS3/rpcs3-binaries-linux-arm64", "RPCS3/rpcs3-binaries-mac"],
                    "flathub": "net.rpcs3.RPCS3",
                    "systems": [PS3]},
    "ppsspp":      {"name": "PPSSPP",      "source": "sourceforge", "project": "ppsspp.mirror",
                    "flathub": "org.ppsspp.PPSSPP",
                    "systems": [PSP]},
    "vita3k":      {"name": "Vita3K", "icon": "https://raw.githubusercontent.com/Vita3K/Vita3K/HEAD/android/app/src/main/res/mipmap/ic_launcher.png",      "source": "github", "repo": "Vita3K/Vita3K",
                    "tag": "continuous",                 # rolling build
                    "systems": [VITA]},
    # --- Microsoft ---
    "xemu":        {"name": "xemu", "icon": "https://raw.githubusercontent.com/xemu-project/xemu/HEAD/ui/icons/xemu-icon.ico",        "source": "github", "repo": "xemu-project/xemu",
                    "systems": [XBOX]},
    "xenia_manager": {"name": "Xenia Manager", "icon": "https://raw.githubusercontent.com/xenia-manager/xenia-manager/HEAD/source/XeniaManager.BigScreen/Assets/icon.ico", "source": "github",
                    "repo": "xenia-manager/xenia-manager", "default_os": "Windows",
                    "systems": [X360], "note": "installs and manages the Xenia emulator"},
    # --- Multi-system ---
    "ares":        {"name": "ares", "icon": "https://raw.githubusercontent.com/ares-emulator/ares/HEAD/desktop-ui/resource/ares.png",        "source": "github", "repo": "ares-emulator/ares",
                    "systems": [NES, SNES, N64, GB, GBC, GBA, SG1000, SMS, GG, MD, SCD, S32X,
                                PCE, PCECD, SGX, NGP, NGPC, NEOGEO, WS, WSC, PS1, ATARI2600,
                                COLECO, MSX, ZX]},
    # RetroArch: GitHub releases hold only source code; builds come from libretro's buildbot.
    # The all-cores bundle (RetroArch_cores.7z, large) has its own question in the picker
    # (setting "retroarch_cores"); it is saved in <OS>/extras/RetroArch cores/.
    "retroarch":   {"name": "RetroArch",   "source": "retroarch", "flathub": "org.libretro.RetroArch",
                    "systems": [LIBRETRO_SYSTEMS], "note": "frontend for libretro cores"},
    # --- More Nintendo / Sony ---
    "gopher64":    {"name": "gopher64", "icon": "https://raw.githubusercontent.com/gopher64/gopher64/HEAD/data/icon/gopher64.png",    "source": "github", "repo": "gopher64/gopher64",
                    "systems": [N64]},
    "shadps4":     {"name": "shadPS4", "icon": "https://raw.githubusercontent.com/shadps4-emu/shadPS4/HEAD/src/resources/shadps4.png",     "source": "github", "repo": "shadps4-emu/shadPS4",
                    "systems": [PS4]},
    # KytyPS5: PlayStation 5 translation layer (date-stamped builds, e.g. KytyPS5-2026-12-04-d3e3251)
    "kytyps5":     {"name": "KytyPS5", "icon": "https://raw.githubusercontent.com/KytyPS5/KytyPS5/HEAD/docs/logo.svg",     "source": "github", "repo": "KytyPS5/KytyPS5",
                    "systems": [PS5], "note": "PlayStation 5 translation layer"},
    "gearsystem":  {"name": "Gearsystem", "icon": "https://raw.githubusercontent.com/drhelius/Gearsystem/HEAD/platforms/flatpak/icons/256x256.png",  "source": "github", "repo": "drhelius/Gearsystem",
                    # .mcpb = MCP server bundles (for AI assistants), not the emulator
                    "extra_re": [("unsorted", r"\.mcpb$")],
                    "systems": [SG1000, SMS, GG]},
    "ymir":        {"name": "Ymir", "icon": "https://raw.githubusercontent.com/ymir-emu/Ymir/HEAD/apps/ymir-sdl3/res/ymir.png",        "source": "github", "repo": "ymir-emu/Ymir",
                    "systems": [SAT]},
    "skyemu":      {"name": "SkyEmu", "icon": "https://raw.githubusercontent.com/skylersaleh/SkyEmu/HEAD/src/resources/icons/icon.png",      "source": "github", "repo": "skylersaleh/SkyEmu",
                    "systems": [GB, GBC, GBA, NDS]},
    "noods":       {"name": "NooDS", "icon": "https://raw.githubusercontent.com/Hydr8gon/NooDS/HEAD/icon/icon-linux.png",       "source": "github", "repo": "Hydr8gon/NooDS",
                    "tag": "release",              # rolling build of the latest code
                    "systems": [NDS, GBA]},
    # Panda3DS: GitHub releases stopped at v0.9 (Dec 2024); its download page offers the
    # current development builds through nightly.link, which is what this uses.
    "panda3ds":    {"name": "Panda3DS", "icon": "",    "source": "nightly_link", "repo": "wheremyfoodat/Panda3DS",
                    "workflows": {"Qt_Build": "Qt", "Windows_Build": "SDL",
                                  "Linux_AppImage_Build": "SDL-AppImage", "MacOS_Build": "SDL",
                                  "Android_Build": ""},
                    "systems": [N3DS]},
    "cxbx_reloaded": {"name": "Cxbx-Reloaded", "icon": "https://raw.githubusercontent.com/Cxbx-Reloaded/Cxbx-Reloaded/HEAD/src/gui/resource/Cxbx-R.ico", "source": "github",
                    "repo": "Cxbx-Reloaded/Cxbx-Reloaded", "default_os": "Windows",
                    "systems": [XBOX], "note": "development builds only"},
    # xbased: the .appx is a build for Xbox consoles in Dev Mode (kept as an extra, "unsorted")
    "xbased":      {"name": "xbased", "icon": "https://raw.githubusercontent.com/crazyriddler/xbased/HEAD/native/app/win/icon256.png",
                    "source": "github", "repo": "crazyriddler/xbased",
                    "systems": [XBOX]},
    # --- Arcade ---
    "mame":        {"name": "MAME", "icon": "https://raw.githubusercontent.com/mamedev/mame/HEAD/scripts/resources/windows/mame/mame.ico",        "source": "github", "repo": "mamedev/mame",
                    "extra_re": [("source", r"^mame\d+s\.exe$"),        # mame0289s.exe = source
                                 ("unsorted", r"^mame\d+lx\.zip$")],    # machine list (XML)
                    "systems": [ARCADE], "note": "Windows builds only; also many computers and consoles"},
    "fbneo":       {"name": "FinalBurn Neo", "icon": "https://raw.githubusercontent.com/finalburnneo/FBNeo/HEAD/projectfiles/xcode/Emulator/Assets.xcassets/AppIcon.appiconset/icon_256.png", "source": "github", "repo": "finalburnneo/FBNeo",
                    "default_os": "Windows",       # "latest" is a rolling nightly build
                    "systems": [ARCADE, CPS, NEOGEO, MD, PCE, SGX, SMS, GG, SG1000, NES, COLECO, MSX, ZX]},
    # --- Multi-system ---
    "bizhawk":     {"name": "BizHawk", "icon": "https://raw.githubusercontent.com/TASEmulators/BizHawk/HEAD/src/BizHawk.Client.EmuHawk/images/corphawk.png", "source": "github", "repo": "TASEmulators/BizHawk",
                    "systems": [NES, SNES, N64, GB, GBC, GBA, NDS, VB, PS1, SAT, MD, SCD, S32X, SMS, GG,
                                SG1000, PCE, PCECD, ATARI2600, ATARI7800, LYNX, JAG, COLECO, INTV,
                                NGP, NGPC, WS, WSC, C64, ZX, MSX, APPLE2],
                    "note": "made for tool-assisted speedruns"},
    "stella":      {"name": "Stella", "icon": "https://raw.githubusercontent.com/stella-emu/stella/HEAD/docs/graphics/stella_icon.png",      "source": "github", "repo": "stella-emu/stella",
                    "systems": [ATARI2600]},
    # --- Computers ---
    # VICE keeps files in fixed folders on SourceForge; the version is in each filename.
    # Test builds in "experimental binaries" are left out.
    "vice":        {"name": "VICE", "icon": "https://sourceforge.net/p/vice-emu/icon",        "source": "sourceforge", "project": "vice-emu",
                    "sf_path": "/releases/", "sf_version_re": r"(\d+\.\d+(?:\.\d+)?)",
                    "extra_re": [("source", r"^vice-[\d.]+\.tar\.gz$")],
                    "systems": [C64, C128, VIC20, PET, PLUS4]},
    "dosbox_staging": {"name": "DOSBox Staging", "icon": "https://raw.githubusercontent.com/dosbox-staging/dosbox-staging/HEAD/extras/icons/windows/dosbox-staging.ico", "source": "github",
                    "repo": "dosbox-staging/dosbox-staging", "systems": [DOS]},
    "openmsx":     {"name": "openMSX", "icon": "https://raw.githubusercontent.com/openMSX/openMSX/HEAD/share/icons/openMSX-logo-256.png",     "source": "github", "repo": "openMSX/openMSX",
                    "extra_re": [("source", r"^openmsx-[\d.]+\.tar\.gz$")],
                    "systems": [MSX, COLECO]},
    "altirra":     {"name": "Altirra",     "source": "page_versions", "default_os": "Windows",
                    "page": "https://www.virtualdub.org/altirra.html",
                    "link_re": r"/downloads/Altirra-(\d+\.\d+)(?:-ARM64|-src)?\.(?:zip|7z)",
                    "systems": [ATARI8, ATARI5200]},
    # --- Added Dec 2026 (all active in the last year) ---
    # drhelius' emulators share Gearsystem's file names (.mcpb = MCP server bundles for AI assistants)
    "gearboy":     {"name": "Gearboy", "icon": "https://raw.githubusercontent.com/drhelius/Gearboy/HEAD/platforms/shared/desktop/icons/gearboy-256.png",     "source": "github", "repo": "drhelius/Gearboy",
                    "extra_re": [("unsorted", r"\.mcpb$")], "systems": [GB, GBC]},
    "geargrafx":   {"name": "Geargrafx", "icon": "https://raw.githubusercontent.com/drhelius/Geargrafx/HEAD/platforms/shared/desktop/icons/geargrafx-256.png",   "source": "github", "repo": "drhelius/Geargrafx",
                    "extra_re": [("unsorted", r"\.mcpb$")], "systems": [PCE, PCECD, SGX]},
    "gearcoleco":  {"name": "Gearcoleco", "icon": "https://raw.githubusercontent.com/drhelius/Gearcoleco/HEAD/platforms/shared/desktop/icons/gearcoleco-256.png",  "source": "github", "repo": "drhelius/Gearcoleco",
                    "extra_re": [("unsorted", r"\.mcpb$")], "systems": [COLECO]},
    "gearlynx":    {"name": "Gearlynx", "icon": "https://raw.githubusercontent.com/drhelius/Gearlynx/HEAD/platforms/shared/desktop/icons/gearlynx-256.png",    "source": "github", "repo": "drhelius/Gearlynx",
                    "extra_re": [("unsorted", r"\.mcpb$")], "systems": [LYNX]},
    "hades":       {"name": "Hades", "icon": "https://raw.githubusercontent.com/hades-emu/Hades/HEAD/resource/windows/hades.ico",       "source": "github", "repo": "hades-emu/Hades",
                    "systems": [GBA]},
    "fceux":       {"name": "FCEUX", "icon": "https://raw.githubusercontent.com/TASEmulators/fceux/HEAD/fceux1.png",       "source": "github", "repo": "TASEmulators/fceux",
                    "systems": [NES]},
    "melonds_android": {"name": "melonDS Android", "icon": "https://raw.githubusercontent.com/rafaelvcaetano/melonDS-android/HEAD/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png", "source": "github",
                    "repo": "rafaelvcaetano/melonDS-android", "systems": [NDS]},
    # Hydra: macOS only for now (Arm / x86 SwiftUI builds)
    "hydra":       {"name": "Hydra",       "source": "github", "repo": "SamoZ256/hydra",
                    "default_os": "macOS", "systems": [SWITCH], "note": "early development; macOS only"},
    "jgenesis":    {"name": "jgenesis", "icon": "https://raw.githubusercontent.com/jsgroth/jgenesis/HEAD/frontend/jgenesis.ico",    "source": "github", "repo": "jsgroth/jgenesis",
                    "systems": [MD, SCD, S32X, SMS, GG, SG1000, NES, SNES, GB, GBC, GBA]},
    # Supermodel publishes a dated build for every change
    "supermodel":  {"name": "Supermodel", "icon": "https://raw.githubusercontent.com/trzy/Supermodel/HEAD/Resources/supermodel.ico",  "source": "github", "repo": "trzy/Supermodel",
                    "systems": [MODEL3]},
    "xenia_canary": {"name": "Xenia Canary", "icon": "https://raw.githubusercontent.com/xenia-canary/xenia-canary/HEAD/assets/icon/256.png", "source": "github",
                    "repo": "xenia-canary/xenia-canary-releases", "systems": [X360]},
    "xenia_edge":  {"name": "Xenia Edge", "icon": "https://raw.githubusercontent.com/has207/xenia-edge/HEAD/assets/icon/256.png",  "source": "github", "repo": "has207/xenia-edge",
                    "systems": [X360], "note": "fork of Xenia Canary"},
    # DOSBox-X: mingw / vsbuild / hx-dos files don't say "win"
    "dosbox_x":    {"name": "DOSBox-X", "icon": "https://raw.githubusercontent.com/joncampbell123/dosbox-x/HEAD/DOSBox-Logo-2-680x350.png",    "source": "github", "repo": "joncampbell123/dosbox-x",
                    "default_os": "Windows", "systems": [DOS], "note": "also Windows 9x and PC-98"},
    "86box":       {"name": "86Box", "icon": "https://raw.githubusercontent.com/86Box/86Box/HEAD/src/qt/icons/86Box-green.ico",       "source": "github", "repo": "86Box/86Box",
                    "systems": [PC_VINTAGE]},
    "amiberry":    {"name": "Amiberry", "icon": "https://raw.githubusercontent.com/BlitterStudio/amiberry/HEAD/packaging/linux/icons/256x256/amiberry.png",    "source": "github", "repo": "BlitterStudio/amiberry",
                    "extra_re": [("source", r"sources\.tar")], "systems": [AMIGA]},
    "applewin":    {"name": "AppleWin", "icon": "https://raw.githubusercontent.com/AppleWin/AppleWin/HEAD/resource/APPLEWIN.ICO",    "source": "github", "repo": "AppleWin/AppleWin",
                    "default_os": "Windows", "systems": [APPLE2]},
    "zesarux":     {"name": "ZEsarUX", "icon": "https://raw.githubusercontent.com/chernandezba/zesarux/HEAD/src/zesarux_256.png",     "source": "github", "repo": "chernandezba/zesarux",
                    "exclude": r"^(LEEME|README|MD5SUM)$",       # text files without an extension
                    "systems": [ZX], "note": "also other Sinclair, Amstrad and 8-bit computers"},
    # Ruffle: occasional stable releases, a nightly build (pre-release) almost every day
    "ruffle":      {"name": "Ruffle", "icon": "https://raw.githubusercontent.com/ruffle-rs/ruffle/HEAD/desktop/assets/Assets.xcassets/RuffleMacIcon.iconset/icon_256x256.png",      "source": "github", "repo": "ruffle-rs/ruffle",
                    "systems": [FLASH]},
}

# --------------------------------------------------------------------------
# Launchers / frontends: saved in <chosen folder>/launchers/<Name>/, with the same folder
# layout, OS, CPU, extras, archive and unpack rules as the emulators. Same keys as
# EMULATORS, plus:
#   platforms:  what it runs on (shown in the picker and emulators.txt)
#   about:      one-line description
#   manual:     text - no direct download link exists; the run explains where to get it
# For launchers, "pre-release" means the newest release of any kind (betas included);
# those files go in a pre-release/ folder, tracked separately from stable.
# --------------------------------------------------------------------------
LAUNCHERS = {
    "retrobat":  {"name": "RetroBat", "icon": "https://raw.githubusercontent.com/RetroBat-Official/retrobat/HEAD/resources/retrobat_icon.ico",  "source": "github", "repo": "RetroBat-Official/retrobat",
                  "platforms": "Windows",
                  "about": "EmulationStation frontend bundled with RetroArch and emulators"},
    "playnite":  {"name": "Playnite", "icon": "https://raw.githubusercontent.com/JosefNemec/Playnite/HEAD/source/Playnite.DesktopApp/Themes/Desktop/Default/Images/applogo.png",  "source": "github", "repo": "JosefNemec/Playnite",
                  "default_os": "Windows", "platforms": "Windows",
                  "about": "game library manager for PC stores and emulators"},
    "es_de":     {"name": "ES-DE",     "source": "forgejo", "host": "https://git.es-de.org",
                  "repo": "application/es-de-frontend", "default_os": "Windows",
                  "platforms": "Windows, macOS, Linux",
                  "about": "EmulationStation Desktop Edition frontend"},
    "daijishou": {"name": "Daijishou", "icon": "https://a.fsdn.com/allura/mirror/daijish/icon", "source": "github", "repo": "TapiocaFox/Daijishou",
                  "platforms": "Android", "about": "Android frontend"},
    "cocoonfe":  {"name": "CocoonFE", "icon": "",  "source": "github", "repo": "KansoMirai/CocoonFE",
                  "platforms": "Android", "about": "Android frontend"},
    "argosy":    {"name": "Argosy Launcher", "source": "github", "repo": "rommapp/argosy-launcher",
                  "platforms": "Android", "about": "Android launcher for RomM (self-hosted ROM library)"},
    "iisu":      {"name": "iiSU", "icon": "https://raw.githubusercontent.com/iisu-network/iiSU/HEAD/.github/assets/iiSU_Logo.svg",      "source": "github", "repo": "iisu-network/iiSU",
                  "platforms": "Android", "about": "Android launcher (alpha)"},
    # Pegasus: the rolling "continuous" build (its tagged releases stopped in 2024)
    "pegasus":   {"name": "Pegasus", "icon": "https://raw.githubusercontent.com/mmatyas/pegasus-frontend/HEAD/src/app/platform/android/res/mipmap-xxxhdpi/icon.png",   "source": "github", "repo": "mmatyas/pegasus-frontend",
                  "tag": "continuous", "default_os": "Linux",     # x11 / Raspberry Pi / ODROID builds
                  "platforms": "Windows, Linux, Android", "about": "customisable game launcher (alpha)"},
    "attractplus": {"name": "Attract-Mode Plus", "icon": "https://raw.githubusercontent.com/oomek/attractplus/HEAD/util/linux/attract-mode-plus.png", "source": "github", "repo": "oomek/attractplus",
                  "platforms": "Windows, macOS, Linux", "about": "arcade-style frontend for cabinets and TVs"},
    "retrodeck": {"name": "RetroDECK", "icon": "https://raw.githubusercontent.com/RetroDECK/RetroDECK/HEAD/res/font/retrodeck.png", "source": "github", "repo": "RetroDECK/RetroDECK",
                  "exclude": r"Artifact|\.sha$",                  # build artifacts for its updater
                  "platforms": "Linux", "about": "all-in-one emulation suite (Flatpak), made for the Steam Deck"},
    "shadps4_qtlauncher": {"name": "shadPS4 Qt Launcher", "icon": "https://raw.githubusercontent.com/shadps4-emu/shadPS4/HEAD/src/resources/shadps4.png", "source": "github",
                  "repo": "shadps4-emu/shadps4-qtlauncher",
                  "platforms": "Windows, macOS, Linux", "about": "game list and launcher for shadPS4"},
    "lemuroid":  {"name": "Lemuroid", "icon": "https://raw.githubusercontent.com/Swordfish90/Lemuroid/HEAD/lemuroid-app/icon/lemuroid_web.png",  "source": "github", "repo": "Swordfish90/Lemuroid",
                  "platforms": "Android", "about": "Android frontend with built-in libretro emulators"},
    "lutris":    {"name": "Lutris",    "source": "github", "repo": "lutris/lutris",
                  "flathub": "net.lutris.Lutris", "platforms": "Linux",
                  "about": "game library for Linux: emulators, Wine, Steam and more in one place"},
    "winlator":  {"name": "Winlator", "icon": "https://raw.githubusercontent.com/brunodev85/winlator/HEAD/logo.png",  "source": "github", "repo": "brunodev85/winlator",
                  "platforms": "Android", "about": "runs Windows games on Android (Wine + Box64)"},
}
for _cfg in LAUNCHERS.values():
    _cfg.update(kind="launcher", nightly_dir="pre-release", nightly_label="pre-release")

# --------------------------------------------------------------------------
# Tools (ROM managers, disc image converters, scrapers, library tools...): saved in
# <chosen folder>/tools/<Name>/ (rom-tools/ before 1.6.0).
# The same keys and rules as LAUNCHERS (platforms, about, manual; "pre-release" = newest
# of any kind).
# --------------------------------------------------------------------------
TOOLS = {
    "igir":        {"name": "Igir", "icon": "https://raw.githubusercontent.com/emmercm/igir/HEAD/static/favicon.svg",
                    "source": "github", "repo": "emmercm/igir",
                    "platforms": "Windows, macOS, Linux",
                    "about": "sorts, checks and renames ROM collections using DAT files (command line)"},
    "jrommanager": {"name": "JRomManager", "icon": "https://raw.githubusercontent.com/optyfr-org/JRomManager/HEAD/dist/JRomManager.ico", "source": "github", "repo": "optyfr-org/JRomManager",
                    "exclude": r"apidocs", "platforms": "Windows, macOS, Linux",
                    "about": "ROM manager with a window, in the style of clrmamepro"},
    "oxyromon":    {"name": "oxyromon", "icon": "https://raw.githubusercontent.com/alucryd/oxyromon/HEAD/desktop/icons/icon.png",
                    "source": "github", "repo": "alucryd/oxyromon",
                    "platforms": "Windows, macOS, Linux",
                    "about": "ROM collection manager for No-Intro / Redump DATs (command line + desktop app)"},
    "retool":      {"name": "Retool", "icon": "https://raw.githubusercontent.com/unexpectedpanda/retool/HEAD/docs/images/retool.png", "source": "github", "repo": "unexpectedpanda/retool",
                    "default_os": "Windows", "platforms": "Windows",
                    "about": "filters DAT files down to one copy of each game (1G1R)"},
    "romvault":    {"name": "RomVault", "source": "page_versions", "page": "https://www.romvault.com/",
                    "link_re": r"download/ROMVault_V(\d+\.\d+\.\d+)(?:_net\d+)?\.zip",
                    "default_os": "Windows", "platforms": "Windows",
                    "about": "checks and repairs ROM sets against DAT files"},
    "sabretools":  {"name": "SabreTools", "icon": "https://raw.githubusercontent.com/SabreTools/SabreTools/HEAD/images/sabretools-square.png", "source": "github", "repo": "SabreTools/SabreTools",
                    "exclude": r"\.s?nupkg$", "platforms": "Windows, macOS, Linux",
                    "about": "converts, merges, splits and compares DAT files (command line)"},
    "emudeck":     {"name": "EmuDeck", "icon": "https://raw.githubusercontent.com/EmuDeck/emudeck-electron/HEAD/assets/icons/256x256.png", "source": "github", "repo": "EmuDeck/emudeck-electron",
                    "platforms": "Windows, Linux",
                    "about": "installs and configures emulators (Steam Deck / PC)"},
    "steam_rom_manager": {"name": "Steam ROM Manager", "icon": "https://raw.githubusercontent.com/SteamGridDB/steam-rom-manager/HEAD/src/assets/icons/steam-rom-manager.svg", "source": "github",
                    "repo": "SteamGridDB/steam-rom-manager", "platforms": "Windows, macOS, Linux",
                    "about": "adds ROMs and emulators to your Steam library, with artwork"},
    "boilr":       {"name": "BoilR", "icon": "https://raw.githubusercontent.com/PhilipK/BoilR/HEAD/apps/boilr-tauri/icons/icon.ico", "source": "github", "repo": "PhilipK/BoilR",
                    "platforms": "Windows, Linux",
                    "about": "adds games from other launchers and emulators to your Steam library"},
    "skyscraper":  {"name": "Skyscraper", "icon": "https://raw.githubusercontent.com/Gemba/skyscraper/HEAD/docs/resources/skyscraper_logo.png", "source": "github", "repo": "Gemba/skyscraper",
                    "platforms": "Linux", "about": "scrapes artwork and game info for frontends (command line)"},
    "namdhc":      {"name": "namDHC", "source": "github", "repo": "umageddon/namDHC",
                    "default_os": "Windows", "platforms": "Windows",
                    "about": "converts disc images to and from CHD in batches (chdman with a window)"},
    "psxpackager": {"name": "PSXPackager", "source": "github", "repo": "RupertAvery/PSXPackager",
                    "default_os": "Windows",                       # PsxPackagerGUI.zip
                    "platforms": "Windows, macOS, Linux",
                    "about": "converts PlayStation disc images to PBP and back"},
    "extract_xiso": {"name": "extract-xiso", "source": "github", "repo": "XboxDev/extract-xiso",
                    "platforms": "Windows, macOS, Linux",
                    "about": "creates and extracts Xbox ISO images (command line)"},
    "repackinator": {"name": "Repackinator", "icon": "https://raw.githubusercontent.com/Team-Resurgent/Repackinator/HEAD/Linux/share/icons/hicolor/256x256/apps/repackinator.png", "source": "github", "repo": "Team-Resurgent/Repackinator",
                    "exclude": r"\.nfo$", "platforms": "Windows, macOS, Linux",
                    "about": "converts Xbox games to CCI / CSO and keeps them organised"},
    "nsz":         {"name": "nsz", "icon": "https://raw.githubusercontent.com/nicoboss/nsz/HEAD/nsz/gui/nsZip.png", "source": "github", "repo": "nicoboss/nsz",
                    "platforms": "Windows, macOS, Linux",
                    "about": "compresses and decompresses Switch game files (NSZ / XCZ)"},
    "rahasher":    {"name": "RAHasher", "source": "github", "repo": "RetroAchievements/RALibretro",
                    "platforms": "Windows, Linux",
                    "about": "RetroAchievements' tool that checks which ROMs it supports (command line)"},
    "rom_properties": {"name": "ROM Properties", "icon": "https://raw.githubusercontent.com/GerbilSoft/rom-properties/HEAD/scripts/icons/w10-rom-256.png", "source": "github", "repo": "GerbilSoft/rom-properties",
                    "default_os": "Windows", "platforms": "Windows",
                    "about": "shows ROM details and icons in Windows Explorer"},
}
for _cfg in TOOLS.values():
    _cfg.update(kind="tool", nightly_dir="pre-release", nightly_label="pre-release")

# Which releases to follow, for each launcher / tool (saved in selection.json)
SIDE_VERSIONS = {"stable": "stable releases only",
                 "prerelease": "newest release, betas / pre-releases included",
                 "both": "both (pre-releases go in a pre-release/ folder)"}

# --------------------------------------------------------------------------
# Folder layout. The folder you choose holds one folder per list:
#   <chosen folder>/emulators/        EMULATORS, plus this script's own files
#                                     (selection.json, emulators.txt, README.txt, the log...)
#   <chosen folder>/launchers/        LAUNCHERS
#   <chosen folder>/tools/        TOOLS
# Each of the three can have a folder of its own instead (the app's Settings, or
# --emulators-dir / --launchers-dir / --tools-dir); set_folders() works it all out.
# In the code, `root` is always the emulators folder, and folder_of() finds the other two.
# Older versions used the emulators folder itself as the chosen folder and kept the
# launchers inside it (_Launchers/); upgrade_layout() moves them out, once.
# --------------------------------------------------------------------------
EMULATORS_DIR = "emulators"
LAUNCHERS_DIR = "launchers"
TOOLS_DIR = "tools"
OLD_TOOLS_DIR = "rom-tools"                          # its name before 1.6.0
OLD_LAUNCHERS_DIRS = ("_Launchers", "Launchers")    # inside the emulators folder, in older versions
# The lists that sit beside the emulators. table: their definitions; dir: their folder;
# sel: their key in selection.json; the rest is how the text talks about them.
SIDE_LISTS = {
    "launcher": {"table": LAUNCHERS, "dir": LAUNCHERS_DIR, "sel": "launchers",
                 "title": "Launchers", "what": "launchers / frontends", "one": "launcher"},
    "tool":     {"table": TOOLS, "dir": TOOLS_DIR, "sel": "tools",
                 "title": "Tools", "what": "tools", "one": "tool"},
}
# The app's settings (gui.json) for a folder of their own, per kind ("" = the default)
FOLDER_SETTINGS = {"emulator": "emulators_folder", "launcher": "launchers_folder", "tool": "tools_folder"}
# This run's folders, from set_folders(): "master" = the main download folder (the
# defaults are inside it); "launcher" / "tool" = a folder of their own, if they have one.
FOLDERS = {}


def set_folders(chosen, own=None):
    """Work out the folders from the main download folder you chose and any folders of
    their own ({kind: path or ""}). Fills FOLDERS and returns the emulators folder (root)."""
    chosen, own = Path(chosen), own or {}
    FOLDERS.clear()
    # an emulators folder chosen as the main folder (versions before 1.3.0): the folder
    # above it is the main one (not when the emulators have a folder of their own - that
    # may be the main folder itself)
    FOLDERS["master"] = chosen.parent if is_emulators_folder(chosen) and not own.get("emulator") else chosen
    for kind in SIDE_LISTS:
        if own.get(kind):
            FOLDERS[kind] = Path(own[kind]).expanduser()
    return Path(own["emulator"]).expanduser() if own.get("emulator") else emulators_folder(chosen)


def folder_of(root, kind):
    """The folder that entries of this kind ("emulator", "launcher" or "tool") are saved in.
    root is the emulators folder. The others are in the main folder (beside the emulators,
    unless those have a folder of their own), or in a folder of their own (FOLDERS).
    Launchers that couldn't be moved out of an older layout yet are still found in their
    old place."""
    root = Path(root)
    if kind == "emulator":
        return root
    new = _side_folder(root, kind)
    if kind == "launcher" and not FOLDERS.get(kind) and not new.exists():
        for name in _exact_names(root, OLD_LAUNCHERS_DIRS):
            if (root / name).is_dir():
                return root / name
    if kind == "tool" and not FOLDERS.get(kind) and not new.exists():
        old = new.parent / OLD_TOOLS_DIR                # rom-tools/, until upgrade_layout renames it
        if _exact_names(new.parent, [OLD_TOOLS_DIR]) and old.is_dir():
            return old
    return new


def _exact_names(folder, names):
    """Which of `names` are in `folder`, spelt exactly so. Path.exists() isn't enough: on
    Windows, macOS and network shares (SMB) names ignore case, so asking for "Launchers"
    finds "launchers" too."""
    try:
        present = set(os.listdir(folder))
    except OSError:
        return []
    return [n for n in names if n in present]


def _side_folder(root, kind):
    """Where the launchers / tools go: their own folder, else <main folder>/<dir>."""
    if FOLDERS.get(kind):
        return Path(FOLDERS[kind])
    return Path(FOLDERS.get("master") or Path(root).parent) / SIDE_LISTS[kind]["dir"]


def all_folders(root, outermost=False):
    """The emulators, launchers and tools folders, those that exist. outermost:
    leave out a folder inside another one in the list (launchers still in their old place
    inside the emulators folder), for code that searches each folder and everything in it."""
    found = [f for f in dict.fromkeys([Path(root)] + [folder_of(root, k) for k in SIDE_LISTS])
             if f.is_dir()]
    if outermost:
        found = [f for f in found if not any(g != f and g in f.parents for g in found)]
    return found


def kind_of(key):
    """("emulator" | "launcher" | "tool", its definition) for a key, or (None, None)."""
    if key in EMULATORS:
        return "emulator", EMULATORS[key]
    for kind, side in SIDE_LISTS.items():
        if key in side["table"]:
            return kind, side["table"][key]
    return None, None


LINUX_FORMATS = ["appimage", "deb", "rpm", "flatpak", "archive"]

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
# Data types
# --------------------------------------------------------------------------
@dataclass
class Asset:
    """One downloadable file in a release.

    name: filename; url: where to get it; os: Windows / Linux / macOS / Android / iOS / Other;
    size: bytes (0 = unknown); digest: "sha256:..." or "md5:..." from the host, if given;
    sig: identifies this exact upload (digest, or upload time + size, or ETag), so an
    unchanged file is recognised even in a newer release; extra: extras category, or "".
    """
    name: str
    url: str
    os: str
    size: int = 0
    digest: str = ""          # e.g. "sha256:abcd..." when the host provides it
    sig: str = ""             # identifies this exact file (digest, timestamp+size, ETag...);
                              # an unchanged sig means the file on disk is still current
    extra: str = ""           # "" for the emulator itself, else an EXTRA_TYPES category


@dataclass
class Release:
    """What a fetcher returns for a source's latest release.

    version: label shown to you and used to name archived files; key: changes whenever
    the release changes (so the script knows it is new); assets: its files.
    """
    version: str              # human readable
    key: str                  # changes whenever the files change
    assets: list = field(default_factory=list)
    notes: str = ""           # release notes (Markdown on GitHub / Forgejo / GitLab), if the host gives any
    date: str = ""            # release date, YYYY-MM-DD, if known
    url: str = ""             # this release's own page, if known


NOTES_LIMIT = 20_000          # characters of release notes kept (some changelogs are huge)


def _notes(text):
    """Release notes, cut down to NOTES_LIMIT characters."""
    text = (text or "").strip().replace("\r\n", "\n")
    if len(text) > NOTES_LIMIT:
        text = text[:NOTES_LIMIT].rstrip() + "\n\n*(cut short - see the release page for the rest)*"
    return text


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
    headers = {"User-Agent": UA}
    host = urllib.parse.urlsplit(url).netloc
    if plain_ua or any(host == h or host.endswith("." + h) for h in PLAIN_UA_HOSTS):
        headers["User-Agent"] = PLAIN_UA
    token = GITHUB["token"]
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


APP_DIR_NAME = "emutracker"
# The folders' name before 1.7.0: "Emu Tracker" on Windows and macOS, "emu-tracker" on Linux
OLD_APP_DIR_NAME = "Emu Tracker" if sys.platform in ("win32", "darwin") else "emu-tracker"


def _os_app_dirs(name):
    """(settings folder, cache folder) called `name`, in this OS's usual places."""
    home = Path.home()
    if sys.platform == "win32":
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return roaming / name, local / name / "cache"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / name, home / "Library" / "Caches" / name
    return (Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / name,
            Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / name)


def move_old_app_dirs(pairs):
    """Rename folders from before 1.7.0 to their new names: [(old, new), ...]. Only when the
    old one exists and the new one doesn't; a folder left empty by the move (Windows keeps the
    cache inside "Emu Tracker") is removed. Returns the folders moved."""
    moved = []
    for old, new in pairs:
        if not old.is_dir() or new.exists():
            continue
        try:
            new.parent.mkdir(parents=True, exist_ok=True)
            old.rename(new)
            moved.append(new)
        except OSError as e:
            print(f"(couldn't move {old} to {new}: {e} - starting with empty settings there)")
            continue
        if old.parent.name == OLD_APP_DIR_NAME:
            with contextlib.suppress(OSError):
                old.parent.rmdir()                  # only if empty
    return moved


def default_app_dirs():
    """(settings folder, cache folder) on this computer, in each OS's usual place:
    Linux    ~/.config/emutracker                        ~/.cache/emutracker   (XDG_* respected)
    Windows  %APPDATA%\\emutracker                       %LOCALAPPDATA%\\emutracker\\cache
    macOS    ~/Library/Application Support/emutracker   ~/Library/Caches/emutracker"""
    return _os_app_dirs(APP_DIR_NAME)


def upgrade_app_dirs():
    """Move this computer's settings and cache folders from their names before 1.7.0. Called
    at the start of a real run of the app or the command line - never just for looking the
    folders up (--version, --help, tests, scripts), so nothing moves by accident."""
    return move_old_app_dirs(zip(_os_app_dirs(OLD_APP_DIR_NAME), _os_app_dirs(APP_DIR_NAME)))


# Where the app keeps its data. By default everything is on this computer (default_app_dirs).
# The app can keep it somewhere else instead - e.g. with the collection on an external drive
# or NAS, so another computer picks up the same settings. Where it went is written in a small
# file that always stays in this computer's settings folder (it can't be kept with the data:
# it's how the data is found):
#   data_location.json  {"folder": "<path>" or "" (this computer),
#                        "token": "computer" | "data",   where the GitHub token is kept
#                        "cache": "computer" | "data"}   where release info and icons are cached
# The token stays on this computer unless chosen otherwise: shared drives often can't keep a
# file private.
DATA_POINTER = "data_location.json"
DATA_DEFAULTS = {"folder": "", "token": "computer", "cache": "computer"}
DATA_IN_COLLECTION = "app-data"     # "With my collection": <main download folder>/app-data
DATA_FALLBACK = False               # True: the data folder isn't there; this run uses this computer's


def data_location():
    """The app's data location (see DATA_POINTER), with defaults filled in."""
    loc = dict(DATA_DEFAULTS)
    try:
        saved = json.loads((default_app_dirs()[0] / DATA_POINTER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return loc
    if isinstance(saved, dict):
        if isinstance(saved.get("folder"), str):
            loc["folder"] = saved["folder"].strip()
        for key in ("token", "cache"):
            if saved.get(key) in ("computer", "data"):
                loc[key] = saved[key]
    return loc


def save_data_location(folder, token="computer", cache="computer"):
    """Choose where the app keeps its data ("" = this computer). Only writes the pointer:
    moving the files is the app's job (it copies them first, then restarts)."""
    loc = {"folder": str(folder or ""), "token": token, "cache": cache}
    write_safely(default_app_dirs()[0] / DATA_POINTER, json.dumps(loc, indent=2) + "\n")


def data_folder():
    """The folder chosen for the app's data, or None when it's this computer's (the default,
    or for this run only, because the chosen folder isn't there - DATA_FALLBACK)."""
    folder = data_location()["folder"]
    if not folder or DATA_FALLBACK:
        return None
    return Path(folder).expanduser()


def data_folder_missing():
    """The data folder that was chosen, if it isn't there now (drive not connected, NAS
    offline...); else None."""
    folder = data_location()["folder"]
    if folder and not Path(folder).expanduser().is_dir():
        return Path(folder).expanduser()
    return None


def app_dirs():
    """(settings folder, cache folder) the app uses: this computer's (default_app_dirs), or
    the chosen data folder, with the cache in its cache/ folder if that was chosen too."""
    settings, cache = default_app_dirs()
    folder = data_folder()
    if folder is not None:
        settings = folder
        if data_location()["cache"] == "data":
            cache = folder / "cache"
    return settings, cache



def token_create_url():
    """GitHub's page for a new fine-grained token, filled in for Emu Tracker: a name (with this
    computer's, as token names must be unique), a description and an expiry of a year. GitHub's
    defaults do the rest: public repositories, read-only, no permissions."""
    name = f"Emu Tracker ({platform.node() or 'this computer'})"[:40]
    query = urllib.parse.urlencode({"name": name, "expires_in": 366,
                                    "description": "Emu Tracker: checks emulator releases (read-only)"})
    return f"https://github.com/settings/personal-access-tokens/new?{query}"

def token_kept_apart():
    """True when the settings are away from this computer but the token stays here - then the
    app must not keep a copy of the token in its settings file (gui.json) either."""
    return data_folder() is not None and data_location()["token"] == "computer"


def app_folder_setting(key="root"):
    """A folder chosen in the desktop app (its gui.json), or None if it has none: "root" =
    the main download folder; FOLDER_SETTINGS = folders of their own."""
    try:
        path = json.loads((app_dirs()[0] / "gui.json").read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    return Path(path).expanduser() if isinstance(path, str) and path.strip() else None


def app_download_folder():
    """The download folder chosen in the desktop app, or None if it has none."""
    return app_folder_setting("root")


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
        cpu = detect_cpu(a.name)
        if HOST_OS == "Linux" and linux_format(a.name) == "flatpak":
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
            fmt = linux_format(a.name)
            kind = len(order) - order.index(fmt) if fmt in order else None
        elif HOST_OS == "Windows":
            kind = 2 if archive_stem(a.name) else 1 if n.endswith(".exe") and not re.search(r"setup|install", n) else 0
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
        return HOST_OS != "Linux" or linux_format(a.name) in order   # e.g. no .rpm on Ubuntu
    cands = [a for a in rel.assets if usable(a)]
    return max(cands, key=key) if cands else None


def _read_token_file(path):
    """The token in a github_token.txt: the first line that isn't blank or a # comment."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return ""
    return next((l.strip() for l in lines if l.strip() and not l.strip().startswith("#")), "")


TOKEN_TEMPLATE = """# GitHub token for Emu Tracker - the app and the command line (optional)
#
# Without a token GitHub allows 60 checks an hour - not enough for a full run.
# With one it allows 5,000.
#
# To make one: github.com > Settings > Developer settings > Personal access tokens >
# Fine-grained tokens > Generate new token. Repository access: "Public repositories
# (read-only)". No permissions are needed. Give it an expiry date.
#
# Paste the token on its own line below (lines starting with # are ignored).
# Keep this file private.

"""


def token_file():
    """Where the GitHub token is kept: github_token.txt in this computer's settings folder
    (e.g. ~/.config/emutracker/), shared by the app and the command line. Only if the user
    chose to keep it with the app's data (Settings > App data, after a warning) is it in the
    data folder, which may be on a shared drive."""
    return (default_app_dirs()[0] if token_kept_apart() else app_dirs()[0]) / TOKEN_FILE


def write_safely(path, text, private=False):
    """Write a text file so it is never left half-written. The text goes to a temporary file
    next to it, which is saved to disk and then swapped in under the real name in one step.
    A crash, power cut or full disk part-way through leaves the old file as it was, instead of
    a damaged one (a damaged manifest.json would make the next run download everything again).
    The temporary name includes the process and thread, so parallel writes don't share one.
    private=True: only you can read the file (0600; no effect on Windows) - for the GitHub token."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())         # really on the disk before it takes the real name
        if private:
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()                 # don't leave the temporary file behind
        raise


def _write_private(path, text):
    """Write a file only you can read (0600) - for the GitHub token."""
    write_safely(path, text, private=True)


def save_github_token(token):
    """Write the token (or none) to token_file(), with the instructions above it."""
    _write_private(token_file(), TOKEN_TEMPLATE + (token + "\n" if token else ""))


TOKEN_ENV = "EMUTRACKER_GITHUB_TOKEN"       # e.g. set in a container's settings


def load_github_token():
    """The GitHub token: from the TOKEN_ENV environment variable if it's set (how containers
    are usually given settings), else from token_file() - creating that file (with
    instructions, no token) if it doesn't exist. Returns where it came from, or "" if there's
    no token."""
    env = os.environ.get(TOKEN_ENV, "").strip()
    if env:
        GITHUB.update(token=env, source=f"the {TOKEN_ENV} environment variable")
        return GITHUB["source"]
    path = token_file()
    if not path.exists():
        try:
            _write_private(path, TOKEN_TEMPLATE)
        except OSError:
            pass
    token = _read_token_file(path)
    GITHUB.update(token=token, source=str(path) if token else "")
    if token and not re.fullmatch(r"[A-Za-z0-9_]+", token):
        print(f"  !! The GitHub token in {path} contains spaces or other unexpected "
              f"characters - check it was copied correctly.")
    return GITHUB["source"]


def check_github_token():
    """Ask GitHub whether the token works. Returns (ok, message). Checking the rate
    limit doesn't use up any of the hourly checks."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):          # no "GET ..." line
            info = get_json("https://api.github.com/rate_limit")
        core = info["resources"]["core"]
        if core.get("limit", 0) <= 60:
            return False, "GitHub didn't accept it as a token (still limited to 60 checks an hour)"
        return True, f"GitHub accepted it: {core['limit']:,} checks an hour ({core['remaining']:,} left now)"
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return False, "GitHub rejected it (HTTP 401) - it's mistyped, expired or revoked"
        return None, f"couldn't check it with GitHub (HTTP {e.code}); using it anyway"
    except Exception as e:
        return None, f"couldn't check it with GitHub ({e}); using it anyway"


_TOKEN_NEVER = {"set": False}


def ask_for_github_token(root, sel):
    """No token yet and someone is at the keyboard: wait while they paste one into
    github_token.txt, then check it. Returns the token's source ("" if none)."""
    path = token_file()
    print("\nNo GitHub token found. Without one, GitHub allows only 60 checks an hour, which")
    print("isn't enough to check every emulator and launcher. A token raises it to 5,000.")
    print("\n  1. Make a token: github.com > Settings > Developer settings > Personal access")
    print("     tokens > Fine-grained tokens > Generate new token. Repository access:")
    print("     \"Public repositories (read-only)\"; no permissions needed.")
    print("  2. Paste it on its own line at the end of this file and save it:")
    print(f"       {path}")
    print("  3. Come back here and press Enter.")
    while True:
        answer = _ask("\n  Enter = I've saved it   s = skip this time   n = don't ask again: ").lower()
        if answer in ("s", "skip"):
            print("  Continuing without a token.")
            return ""
        if answer in ("n", "no", "never"):
            if sel is not None:
                sel["ask_github_token"] = False
                save_selection(root, sel)
            else:                        # first run: saved once your selection is made
                _TOKEN_NEVER["set"] = True
            print(f"  OK, I won't ask again. You can still paste a token into {path} any time.")
            return ""
        if answer:
            print("  Please press Enter, or type s or n.")
            continue
        source = load_github_token()
        if not source:
            print(f"  No token in {path} yet - is the file saved? (Lines starting with # are ignored.)")
            continue
        ok, message = check_github_token()
        print(f"  {message}")
        if ok is False:
            print(f"  Fix the token in {path}, save it, then press Enter again.")
            GITHUB.update(token="", source="")
            continue
        return source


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
    if re.search(r"linux|appimage|\.flatpak(ref)?$|\.deb$|\.rpm$|ubuntu|debian|fedora", n):
        return "Linux"
    if re.search(r"win|\.exe$|\.msi$", n):
        return "Windows"
    return default


def linux_format(name):
    """Classify a Linux asset: appimage / deb / rpm / flatpak / archive (tarballs etc.)."""
    n = name.lower()
    if n.endswith(".appimage"):
        return "appimage"
    if n.endswith(".deb"):
        return "deb"
    if n.endswith(".rpm"):
        return "rpm"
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
    if re.search(r"arm64|aarch64|armv8", n):
        return "arm64"
    if re.search(r"x86[_-]64|x64|amd64|win64|linux64|64[-_]?bit", n):
        return "x64"
    if re.search(r"armhf|armv7|armeabi|arm32|armel", n):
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


# --------------------------------------------------------------------------
# Log file (<root>/emutracker.log)
# --------------------------------------------------------------------------
LOG_FILE = "emutracker.log"
OLD_LOG_FILE = "emu_tracker.log"            # its name before 1.7.0 (renamed once, by setup_log)
LOG = logging.getLogger("emutracker")
LOG.addHandler(logging.NullHandler())
LOG.propagate = False


def setup_log(root):
    """Start writing to <root>/emutracker.log (rotated at 1 MB, three old logs kept). A log from
    before 1.7.0 (emu_tracker.log, .1 to .3) is renamed to the new name first."""
    root.mkdir(parents=True, exist_ok=True)
    for n in ("", ".1", ".2", ".3"):
        old, new = root / (OLD_LOG_FILE + n), root / (LOG_FILE + n)
        if old.is_file() and not new.exists():
            with contextlib.suppress(OSError):
                old.rename(new)
    h = logging.handlers.RotatingFileHandler(root / LOG_FILE, maxBytes=1_000_000, backupCount=3,
                                             encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    LOG.addHandler(h)
    LOG.setLevel(logging.INFO)


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------
# --explain sets this to a list; build_assets then adds (file name, why it was dropped)
# for each file it leaves out, which would otherwise vanish without a word.
DROPPED = None


def build_assets(cfg, items):
    """Filter raw {name,url,size,digest,sig} items into classified Assets."""
    exclude = re.compile(cfg["exclude"], re.I) if cfg.get("exclude") else None
    seen, assets = set(), []
    for it in items:
        name = it["name"]
        if name in seen:
            continue
        if exclude and exclude.search(name):
            if DROPPED is not None:
                DROPPED.append((name, "left out by this entry's exclude pattern"))
            continue
        seen.add(name)
        extra = extra_category(name)
        if not extra:                        # per-emulator rules, e.g. VICE's vice-3.10.tar.gz is source
            extra = next((cat for cat, rx in cfg.get("extra_re", []) if re.search(rx, name, re.I)), "")
        if not extra and ALWAYS_SKIP_RE.search(name):
            if DROPPED is not None:
                DROPPED.append((name, "never downloaded (.txt, .json, .torrent, update files...)"))
            continue
        os_name = detect_os(name, it.get("default_os") or cfg.get("default_os"))
        if not os_name:
            os_name = "Linux" if name.lower().endswith(".dockerimage") else "Other"
            extra = extra or "unsorted"      # no OS and no category: keep it as unsorted
        digest = it.get("digest") or ""
        assets.append(Asset(name, it["url"], os_name, it.get("size", 0), digest,
                            it.get("sig") or digest, extra))
    return assets


def _gh_release(repo, nightly, tag=None):
    """One GitHub release as JSON: a pinned tag, the newest release of any kind
    (nightly), or the one GitHub marks "latest" (stable), falling back to the newest
    non-draft release when a project only publishes pre-releases.
    """
    api = f"https://api.github.com/repos/{repo}/releases"
    if tag:
        return get_json(f"{api}/tags/{tag}")
    if not nightly:
        try:
            return get_json(f"{api}/latest")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            # /latest is also 404 when every release is a pre-release: fall through and
            # take the newest release of any kind (after checking the repository exists).
            print(f"    (no release marked 'latest' in {repo}; looking at all releases)")
    rel = next((r for r in get_json(f"{api}?per_page=10") if not r.get("draft")), None)
    if rel is None:
        raise RuntimeError(f"no releases published in {repo} (source-only project?)")
    return rel


def github_error(repo, e):
    """Turn a GitHub HTTP error into a message that says what actually happened."""
    if not isinstance(e, urllib.error.HTTPError):
        return str(e)
    if e.code == 451:
        return ("blocked by GitHub for legal reasons (HTTP 451 - usually a DMCA takedown); "
                "the downloads are no longer available there")
    if e.code == 404:
        try:                              # is the repository itself gone, or just the release/tag?
            get_json(f"https://api.github.com/repos/{repo}")
            return "the release or tag was not found (renamed or removed?)"
        except urllib.error.HTTPError as e2:
            if e2.code == 451:
                return github_error(repo, e2)
            if e2.code == 404:
                return "the repository no longer exists (deleted, renamed or made private)"
        except Exception:
            pass
        return "not found (HTTP 404)"
    if e.code == 401:
        return (f"GitHub rejected the token from {GITHUB['source'] or 'your settings'} (HTTP 401) - "
                "it is mistyped, expired or revoked; make a new one (see README.txt)")
    if e.code == 403:
        if GITHUB["token"]:
            return ("HTTP 403 - GitHub refused the request even with your token "
                    "(limit of 5,000 checks an hour reached, or the token lacks access)")
        return ("HTTP 403 - most likely GitHub's limit of 60 checks an hour; "
                "add a GitHub token to raise it (see README.txt)")
    return str(e)


def fetch_github(cfg, nightly):
    """Latest release from GitHub (one or several repositories, optionally pinned tags).
    A rolling tag ("latest", "nightly", "release"...) gets its build date in the version
    label, so each build is archived under its own name.
    """
    repos = cfg.get("repos") or [cfg["repo"]]
    if nightly and cfg.get("nightly_repo"):
        repos = [cfg["nightly_repo"]]

    # "tag" pins one release; "tags" pins several (e.g. one per platform); "tag_os" says which
    # OS an untagged-looking filename belongs to for each pinned tag.
    pinned = cfg.get("tags") or ([cfg["tag"]] if cfg.get("tag") else [None])
    items, tags, stamps, errors, found = [], [], [], [], []
    for repo in repos:
        for want in pinned:
            label = f"{repo}@{want}" if want else repo
            try:
                rel = _gh_release(repo, nightly, want)
            except Exception as e:       # tolerate one missing repo/tag when several are configured
                e = github_error(repo, e)
                errors.append(f"{label}: {e}")
                print(f"    (skipping {label}: {e})")
                continue
            tags.append(rel["tag_name"])
            found.append(rel)
            tag_default = (cfg.get("tag_os") or {}).get(want)
            for a in rel.get("assets", []):
                stamps.append(a.get("updated_at") or "")
                items.append({"name": a["name"], "url": a["browser_download_url"],
                              "size": a.get("size", 0), "digest": a.get("digest"),
                              # identifies this exact upload, so an untouched file in a
                              # multi-repo / rolling release isn't treated as new
                              "sig": a.get("digest") or f"{a.get('updated_at')}|{a.get('size')}",
                              "default_os": tag_default})
    if not tags:
        raise RuntimeError("; ".join(errors) or "no releases found")

    assets = build_assets(cfg, items)
    if not assets and cfg.get("fallback_repo") and cfg["fallback_repo"] not in repos:
        print(f"    (no binaries in {repos[0]}; falling back to {cfg['fallback_repo']})")
        return fetch_github(dict(cfg, repo=cfg["fallback_repo"], repos=None, fallback_repo=None), nightly)

    version = ", ".join(dict.fromkeys(tags))
    # Rolling tags reuse a name, so include asset timestamps in the change key.
    key = f"{version}|{max(stamps, default='')}"
    if not any(re.search(r"\d", t) for t in tags) and max(stamps, default=""):
        # a rolling tag ("latest", "nightly", "release"...): show the build date, so each
        # build gets its own name in _archive instead of all being called "latest"
        version = f"{version} {max(stamps)[:10]}"
    # notes: one release's as they are; several (multi-repo / pinned tags) each under its tag
    bodies = [(r["tag_name"], (r.get("body") or "").strip()) for r in found]
    bodies = [(t, b) for t, b in dict(bodies).items() if b]
    notes = bodies[0][1] if len(bodies) == 1 else "\n\n".join(f"## {t}\n\n{b}" for t, b in bodies)
    # newest of publish dates and file uploads (a rolling tag keeps its 2021 date while
    # its files are replaced with new builds)
    date = max([r.get("published_at") or "" for r in found] + stamps)[:10]
    return Release(version, key, assets, notes=_notes(notes), date=date, url=found[0].get("html_url", ""))


def fetch_forgejo(cfg, nightly):
    """Forgejo/Gitea hosts (Eden, Ryubing). Uses the Gitea-compatible /api/v1."""
    host = cfg["host"].rstrip("/")
    repo = cfg["nightly_repo"] if nightly and cfg.get("nightly_repo") else cfg["repo"]
    base = f"{host}/api/v1/repos/{repo}/releases"
    if nightly:
        rel = next((r for r in get_json(f"{base}?limit=10") if not r.get("draft")), None)
        if rel is None:
            raise RuntimeError(f"no releases found in {repo}")
    else:
        rel = get_json(f"{base}/latest")

    items = [{"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0)}
             for a in rel.get("assets", [])]
    if not items:   # some projects only list files as links in the release notes
        urls = re.findall(r"https?://[^\s)\]\"'<>]+\.(?:AppImage|deb|rpm|zip|7z|dmg|apk|tar\.(?:gz|xz|zst))",
                          rel.get("body") or "")
        items = [{"name": urllib.parse.unquote(u.rsplit("/", 1)[-1]), "url": u} for u in dict.fromkeys(urls)]

    assets = build_assets(cfg, items)
    if not assets:
        raise RuntimeError("release has no downloadable binaries")
    stamp = rel.get("published_at") or rel.get("created_at") or ""
    return Release(rel["tag_name"], f"{rel['tag_name']}|{stamp}", assets,
                   notes=_notes(rel.get("body")), date=stamp[:10], url=rel.get("html_url", ""))


def fetch_gitlab(cfg, nightly):
    """Latest release from a GitLab project (release links and uploaded files)."""
    host = cfg["host"].rstrip("/")
    project = urllib.parse.quote(cfg["repo"], safe="")
    rels = get_json(f"{host}/api/v4/projects/{project}/releases?per_page=5")
    if not rels:
        raise RuntimeError("no releases found")
    rel = rels[0]
    links = (rel.get("assets") or {}).get("links", [])
    items = []
    for l in links:
        url = l.get("direct_asset_url") or l.get("url")
        if url:
            items.append({"name": urllib.parse.unquote(url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]),
                          "url": url})
    assets = build_assets(cfg, items)
    if not assets:
        raise RuntimeError("release has no downloadable binaries")
    stamp = rel.get("released_at") or rel.get("created_at") or ""
    return Release(rel["tag_name"], f"{rel['tag_name']}|{stamp}", assets,
                   notes=_notes(rel.get("description")), date=stamp[:10],
                   url=(rel.get("_links") or {}).get("self", ""))


def fetch_sourceforge(cfg, nightly):
    """SourceForge project file feed (PPSSPP publishes binaries here, not on GitHub).
    By default each version has its own folder (/1.19.3/file). Projects that keep files
    in fixed folders (VICE: /releases/binaries/windows/GTK3VICE-3.10-win64.zip) set
    "sf_path" (only files under this folder) and "sf_version_re" (version in the filename)."""
    project = cfg["project"]
    xml = get_text(f"https://sourceforge.net/projects/{project}/rss?path=/&limit=100")
    media = "{http://video.search.yahoo.com/mrss/}"
    entries, meta = [], {}
    for item in ET.fromstring(xml).iter("item"):
        title = (item.findtext("title") or "").strip()
        if cfg.get("sf_version_re"):
            if not title.startswith(cfg.get("sf_path", "/")):
                continue
            folder, _, fname = title.rpartition("/")
            mv = re.search(cfg["sf_version_re"], fname)
            m = mv and (mv.group(1), folder.lstrip("/"), fname)
        else:
            m = re.match(r"^/?(v?\d+(?:\.\d+)+)/([^/]+)$", title)
            m = m and (m.group(1), m.group(1), m.group(2))
        if m:
            vtext, sub, fname = m
            ver = tuple(int(x) for x in vtext.lstrip("v").split("."))
            entries.append((ver, sub, fname, vtext))
            # The feed gives each file's size and MD5 checksum; used to verify the download.
            content = item.find(f"{media}content")
            if content is not None:
                h = content.find(f"{media}hash")
                algo = (h.get("algo") or "").lower() if h is not None else ""
                size = content.get("filesize") or "0"
                meta[(sub, fname)] = {
                    "size": int(size) if size.isdigit() else 0,
                    "digest": f"{algo}:{h.text.strip().lower()}" if algo and h.text else ""}
    if not entries:
        raise RuntimeError("no versioned files found in the SourceForge feed")
    latest = max(e[0] for e in entries)
    version = next(e[3] for e in entries if e[0] == latest)
    items = [dict({"name": n, "url": f"https://downloads.sourceforge.net/project/{project}/"
                                    f"{urllib.parse.quote(f)}/{urllib.parse.quote(n)}"}, **meta.get((f, n), {}))
             for v, f, n, _ in entries if v == latest]
    assets = build_assets(cfg, items)
    if not assets:
        raise RuntimeError("no binaries in the latest folder")
    return Release(version, f"{version}|" + ",".join(sorted(a.name for a in assets)), assets)


def fetch_dolphin(cfg, nightly):
    """Dolphin: try the updater JSON endpoint, fall back to scraping the download page."""
    branch = "dev" if nightly else "beta"
    assets, version = [], None

    try:
        data = get_json(f"https://dolphin-emu.org/update/latest/{branch}")
        version = data.get("shortrev") or data.get("version")
        for art in data.get("artifacts", []):
            url = art.get("url", "")
            name = url.rsplit("/", 1)[-1]
            os_name = dolphin_os(name, art.get("name", ""))
            if url and os_name:
                assets.append(Asset(name, url, os_name))
    except Exception as e:
        print(f"    (dolphin update API failed: {e}; scraping download page)")

    if not assets:
        html = get_text("https://dolphin-emu.org/download/")
        kind = "builds" if nightly else "releases"
        urls = re.findall(
            rf"https://dl\.dolphin-emu\.org/{kind}/[^\"'\s<>]+\.(?:7z|zip|dmg|apk)", html)
        if not urls:
            raise RuntimeError("couldn't find any Dolphin download links")
        first_dir = urls[0].rsplit("/", 1)[0]          # newest group is listed first
        for url in dict.fromkeys(urls):
            if url.rsplit("/", 1)[0] != first_dir:
                continue
            name = url.rsplit("/", 1)[-1]
            os_name = dolphin_os(name, "")
            if os_name:
                assets.append(Asset(name, url, os_name))
        m = re.search(r"dolphin-(?:master-)?([\w.\-]+?)-(?:x64|ARM64|universal)", urls[0], re.I)
        version = version or (m.group(1) if m else first_dir.rsplit("/", 1)[-1])

    if not assets:
        raise RuntimeError("no Dolphin assets found")
    return Release(str(version), str(version) + "|" + ",".join(sorted(a.name for a in assets)), assets)


def dolphin_os(filename, label):
    """Which OS a Dolphin download is for, from its filename and the site's label."""
    text = f"{filename} {label}".lower()
    if filename.lower().endswith(".apk") or "android" in text:
        return "Android"
    if filename.lower().endswith(".dmg") or "macos" in text or "universal" in text:
        return "macOS"
    if "linux" in text or filename.lower().endswith(".appimage"):
        return "Linux"
    if filename.lower().endswith((".7z", ".zip", ".exe", ".msi")):
        return "Windows"
    return None


def add_flathub(cfg, rel):
    """Add Flathub's .flatpakref installer (a small file that installs the latest
    Flatpak with `flatpak install --from <file>`) for emulators that publish there.
    Flathub bundles can't be downloaded directly, so the .flatpakref is the
    standard way to grab the Flatpak. Skipped if the release already ships a .flatpak.

    The .flatpakref always points at the newest Flathub build, so it never needs
    re-downloading and does not take part in the release key. (Earlier versions put
    the Flathub version into the key, which made the key depend on --os/--linux-formats
    and on whether the Flathub API answered - causing false "updates".)"""
    app_id = cfg.get("flathub")
    if not app_id or any(linux_format(a.name) == "flatpak" for a in rel.assets):
        return
    rel.assets.append(Asset(f"{app_id}.flatpakref",
                            f"https://dl.flathub.org/repo/appstream/{app_id}.flatpakref", "Linux",
                            sig=f"flathub:{app_id}"))


PJ64_BASE = "https://www.pj64-emu.com"


def resolve_filename(url, fallback):
    """Open the file URL (without reading the body) to learn the real filename."""
    with http_open(url) as r:
        if "text/html" in r.headers.get("Content-Type", ""):
            raise RuntimeError(f"{url} returned a web page instead of a file")
        cd = r.headers.get("Content-Disposition", "")
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", cd, re.I)
        if m:
            return urllib.parse.unquote(m.group(1)).strip()
        tail = urllib.parse.unquote(r.geturl().split("?")[0].rstrip("/").rsplit("/", 1)[-1])
        if re.search(r"\.\w{2,4}$", tail):
            return tail
    return fallback


def fetch_pj64(cfg, nightly):
    """Project64: public-releases page -> download page -> /file/<slug>/ link."""
    if nightly:
        raise RuntimeError("Project64 development builds are Patreon-only; use stable")

    html = get_text(f"{PJ64_BASE}/public-releases")
    links = list(dict.fromkeys(
        urllib.parse.urljoin(PJ64_BASE + "/", m)
        for m in re.findall(r"(?:https?://(?:www\.)?pj64-emu\.com)?/download/project64[\w\-.]*", html)))

    # Parse "project64-3-0-1-installer" / "project64-v2-3-2" into (version tuple, kind)
    parsed = []
    for url in links:
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        m = re.match(r"^project64-v?(\d+(?:-\d+)*)(?:-(installer|zip))?$", slug)
        if m:
            parsed.append((tuple(int(x) for x in m.group(1).split("-")), m.group(2), url))
    if not parsed:
        raise RuntimeError("couldn't find any Project64 download links")

    latest = max(v for v, _, _ in parsed)
    version = ".".join(map(str, latest))
    assets, file_slugs = [], []
    for v, kind, page_url in parsed:
        if v != latest:
            continue
        page = get_text(page_url)
        m = re.search(r"(?:https?://(?:www\.)?pj64-emu\.com)?/file/[\w\-.]+/?", page)
        if not m:
            print(f"    (no file link found on {page_url})")
            continue
        file_url = urllib.parse.urljoin(PJ64_BASE + "/", m.group(0))
        file_slugs.append(file_url.rstrip("/").rsplit("/", 1)[-1])
        ext = ".exe" if kind == "installer" else ".zip"
        fallback = file_slugs[-1] + ext
        assets.append(Asset(resolve_filename(file_url, fallback), file_url, "Windows"))

    if not assets:
        raise RuntimeError("no Project64 files found")
    return Release(version, version + "|" + ",".join(sorted(file_slugs)), assets)


def fetch_mednafen(cfg, nightly):
    """Mednafen publishes Windows zips + source on mednafen.github.io."""
    if nightly:
        raise RuntimeError("Mednafen has no nightly channel; use stable")
    html = get_text("https://mednafen.github.io/releases/")
    found = {}
    for m in re.finditer(r"files/(mednafen-(\d+(?:\.\d+)+)-win(?:64|32)\.zip)", html):
        found.setdefault(tuple(int(x) for x in m.group(2).split(".")), []).append(m.group(1))
    if not found:
        raise RuntimeError("couldn't find Mednafen downloads")
    latest = max(found)
    version = ".".join(map(str, latest))
    items = [{"name": n, "url": "https://mednafen.github.io/releases/files/" + n}
            for n in dict.fromkeys(found[latest])]
    return Release(version, version, build_assets(cfg, items))


def _ver_tuple(v):
    """'v1.5.0' / 'v1.5.0-1133-gabc123' -> (1, 5, 0)"""
    return tuple(int(x) for x in re.findall(r"\d+", v.split("-")[0]))


def fetch_redream(cfg, nightly):
    """Redream: stable is v1.5.0; the dev channel carries the current builds."""
    html = get_text("https://redream.io/download")
    pat = re.compile(r"/download/(redream\.([\w]+)-([\w\-]+?)-(v[\d.]+(?:-(\d+)-g[0-9a-f]+)?)\.(?:zip|tar\.gz))")
    rows = []
    for m in pat.finditer(html):
        name, _arch, plat, ver, count = m.groups()
        if "raspberry" in plat:
            continue
        rows.append((ver, int(count) if count else None, name))
    pick = [r for r in rows if (r[1] is not None) == bool(nightly)]
    if not pick:
        raise RuntimeError("no Redream builds found for this channel")

    # Newest = highest version number, then highest dev build count. (Comparing only the
    # build count picked every stable version at once if the page listed more than one.)
    def rank(r):
        """Sort key: version number, then build number (higher = newer)."""
        return (_ver_tuple(r[0]), r[1] or 0)
    best = max(rank(r) for r in pick)
    chosen = [r for r in pick if rank(r) == best]
    ver = chosen[0][0]
    items = [{"name": n, "url": "https://redream.io/download/" + n}
             for n in dict.fromkeys(r[2] for r in chosen)]
    return Release(ver, ver, build_assets(dict(cfg, default_os=None), items))


def _index_links(url):
    """Hrefs from an Apache-style directory listing."""
    html = get_text(url)
    return [urllib.parse.unquote(h) for h in re.findall(r'href="([^"?#]+)"', html)], html


def fetch_yabause(cfg, nightly):
    """Yabause: tuxfamily directory listings (stable per-version folders, rolling dev folder)."""
    base = "https://download.tuxfamily.org/yabause/releases/"
    if nightly:
        links, html = _index_links(base + "travis-ci/")
        names = [l for l in links if re.match(r"yabause-latest-.+\.(zip|apk|exe)$", l)]
        if not names:
            raise RuntimeError("no Yabause dev builds found")
        # The listing rows carry sizes/dates, so use them to detect a rebuilt 'latest' file.
        stamp = hashlib.sha1(re.sub(r"<[^>]+>", " ", html).encode()).hexdigest()[:10]
        items = [{"name": n, "url": base + "travis-ci/" + n} for n in names]
        return Release("dev-" + stamp, "dev-" + stamp, build_assets(cfg, items))

    dirs, _ = _index_links(base)
    vers = sorted({tuple(int(x) for x in d.strip("/").split("."))
                   for d in dirs if re.fullmatch(r"\d+(?:\.\d+)+/", d)}, reverse=True)
    picked, platforms, versions = {}, set(), []
    for v in vers:                       # newest first; take each platform from its newest folder
        vs = ".".join(map(str, v))
        links, _ = _index_links(f"{base}{vs}/")
        here = set()
        for n in links:
            m = re.fullmatch(r"yabause-[\d.]+-(win64|win32|mac)\.(?:zip|exe)", n)
            if m and m.group(1) not in platforms:
                # keyed by filename, so both the .zip and the .exe installer are kept
                picked[n] = {"name": n, "url": f"{base}{vs}/{n}"}
                here.add(m.group(1))
        if here:
            versions.append(vs)
        platforms |= here
        if len(platforms) >= 3:
            break
    if not picked:
        raise RuntimeError("no Yabause binaries found")
    version = max(versions, key=lambda x: tuple(int(i) for i in x.split(".")))
    return Release(version, version + "|" + ",".join(sorted(picked)),
                   build_assets(cfg, list(picked.values())))


def fetch_static(cfg, nightly):
    """Fixed download links (for projects with no release API).

    In EMULATORS, give "urls": a list of either plain URL strings or dicts:
        {"url": "https://host/file.zip", "os": "Windows", "name": "optional-filename.zip"}
    The OS is guessed from the filename when "os" is omitted. A change is detected from
    the server's ETag / Last-Modified / size, so a re-uploaded file is downloaded again.
    Optional "version": "3.64" is just a label shown in the output.
    """
    urls = cfg.get("urls") or []
    if not urls:
        print("  No download links configured yet - add them to this entry's \"urls\" list. Skipping.")
        return None
    items, sigs = [], []
    for u in urls:
        spec = {"url": u} if isinstance(u, str) else dict(u)
        url = spec["url"]
        sig, size, fname = "", 0, None
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                h = r.headers
                sig = "|".join(h.get(k, "") for k in ("ETag", "Last-Modified", "Content-Length"))
                size = int(h.get("Content-Length") or 0)
                m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", h.get("Content-Disposition", ""), re.I)
                fname = urllib.parse.unquote(m.group(1)).strip() if m else None
        except Exception as e:
            print(f"    (couldn't check {url}: {e}; will download if not present)")
        name = spec.get("name") or fname or urllib.parse.unquote(url.split("?")[0].rstrip("/").rsplit("/", 1)[-1])
        item = {"name": name, "url": url, "size": size, "sig": f"static:{sig}" if sig.strip("|") else ""}
        if spec.get("os"):
            item["os"] = spec["os"]
        items.append(item)
        sigs.append(f"{name}:{sig}")
    assets = []
    with contextlib.redirect_stdout(io.StringIO()):       # we report unmatched files ourselves
        guessed = build_assets(dict(cfg, default_os=None), [i for i in items if "os" not in i])
    assets.extend(guessed)
    for it in items:
        if "os" in it:
            assets.append(Asset(it["name"], it["url"], it["os"], it.get("size", 0), sig=it["sig"]))
    known = {a.name for a in assets}
    for it in items:
        if it["name"] not in known:
            print(f"    !! can't tell which OS {it['name']} is for - write it as "
                  f"{{\"url\": \"...\", \"os\": \"Windows\"}} (Windows / Linux / macOS / Android)")
    if not assets:
        raise RuntimeError("none of the configured files could be matched to an OS")
    stamp = hashlib.sha1("|".join(sorted(sigs)).encode()).hexdigest()[:10]
    label = cfg.get("version") or f"static-{stamp}"
    return Release(label, f"{label}|{stamp}", assets)


def fetch_page(cfg, nightly):
    """Download links scraped from a web page (for sites with no release API).
    cfg: "page" (URL), "link_re" (regex for the file links), "os_rules" (list of
    (text in filename, OS) - first match wins). Change detection is the same as for
    "static" sources: the server's ETag / Last-Modified / size of each file."""
    if nightly:
        raise RuntimeError("this site only offers one build per platform; use stable")
    html = get_text(cfg["page"])
    urls, versions = [], {}
    for url in dict.fromkeys(re.findall(cfg["link_re"], html)):
        name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        os_name = next((o for text, o in cfg["os_rules"] if text in name.lower()), None)
        if not os_name:
            print(f"    (can't tell which OS {name} is for - skipping)")
            continue
        urls.append({"url": url, "os": os_name})
        m = re.search(r"(\d+)[.\-](\d+)[.\-](\d+)", name)
        if m:
            versions.setdefault(".".join(m.groups()), []).append(os_name)
    if not urls:
        raise RuntimeError(f"no download links found on {cfg['page']} (page layout changed?)")
    label = ", ".join(f"{v} ({'/'.join(o)})" for v, o in sorted(versions.items())) or None
    return fetch_static(dict(cfg, urls=urls, version=label))


def fetch_page_versions(cfg, nightly):
    """A download page that lists every version (Altirra). cfg: "page" (URL) and
    "link_re" (regex for the file links; group 1 = version). The newest version's
    files are taken."""
    if nightly:
        raise RuntimeError("this site only lists stable releases; use stable")
    html = get_text(cfg["page"])
    found = {}
    for m in re.finditer(cfg["link_re"], html):
        url = urllib.parse.urljoin(cfg["page"], m.group(0))
        found.setdefault(_ver_tuple(m.group(1)), (m.group(1), []))[1].append(url)
    if not found:
        raise RuntimeError(f"no download links found on {cfg['page']} (page layout changed?)")
    version, urls = found[max(found)]
    items = [{"name": urllib.parse.unquote(u.rsplit("/", 1)[-1]), "url": u} for u in dict.fromkeys(urls)]
    assets = build_assets(cfg, items)
    if not assets:
        raise RuntimeError(f"no downloadable files for {version}")
    return Release(version, f"{version}|" + ",".join(sorted(a.name for a in assets)), assets)


def fetch_nightly_link(cfg, nightly):
    """Builds from a project's GitHub Actions, through nightly.link (no GitHub login needed).
    Panda3DS's download page links these. cfg: "repo", "branch", "workflows":
    {workflow: label for the saved filename}. Each build artifact is identified by its id,
    so a file is downloaded again only when a newer build replaces it. GitHub deletes
    artifacts after a while when a project has no new builds; then nothing is found."""
    if nightly:
        raise RuntimeError("these are already development builds; use stable")
    base = f"https://nightly.link/{cfg['repo']}/workflows"
    items, ids, runs = [], [], []
    for wf, label in cfg["workflows"].items():
        wf_url = f"{base}/{wf}/{cfg.get('branch', 'master')}"
        try:
            page = get_text(wf_url)
        except Exception as e:
            print(f"    (no builds from {wf}: {e})")
            continue
        for link in dict.fromkeys(re.findall(rf'href="({re.escape(wf_url)}/[^"/]+?)\.zip"', page)):
            art = urllib.parse.unquote(link.rsplit("/", 1)[-1])
            try:
                detail = get_text(link)
            except Exception as e:
                print(f"    (skipping {art}: {e})")
                continue
            m_art = re.search(r"/actions/artifacts/(\d+)\.zip", detail)
            m_run = re.search(r"/actions/runs/(\d+)/", detail)
            if not m_art:
                continue
            words = re.sub(r"[^A-Za-z0-9_.]+", "-", art).strip("-")
            name = "-".join(x for x in (cfg["name"], label, words) if x) + ".zip"
            url = f"https://nightly.link/{cfg['repo']}/actions/artifacts/{m_art.group(1)}.zip"
            items.append({"name": name, "url": url, "sig": f"artifact:{m_art.group(1)}"})
            ids.append(m_art.group(1))
            if m_run:
                runs.append(int(m_run.group(1)))
    if not items:
        raise RuntimeError("no builds available (GitHub may have expired them)")
    assets = build_assets(cfg, items)
    version = f"build {max(runs)}" if runs else "build"
    return Release(version, "artifacts:" + ",".join(sorted(ids)), assets)


RETROARCH_STABLE = "https://buildbot.libretro.com/stable/"
# (folder under the version, OS, label used in the saved filename)
RETROARCH_PLATFORMS = [("windows/x86_64/", "Windows", "windows-x86_64"),
                       ("windows/x86/", "Windows", "windows-x86"),
                       ("linux/x86_64/", "Linux", "linux-x86_64"),
                       ("linux/x86/", "Linux", "linux-x86"),
                       ("apple/osx/universal/", "macOS", "macos-universal"),
                       ("apple/osx/x86_64/", "macOS", "macos-x86_64"),
                       ("apple/ios-arm64/", "iOS", "ios-arm64"),
                       ("android/", "Android", "android")]


def fetch_retroarch(cfg, nightly):
    """RetroArch stable builds from buildbot.libretro.com/stable/<version>/<platform>/.
    Every platform's file is called RetroArch.7z etc., so files are saved with the
    version and platform in the name, e.g. RetroArch-1.22.2-windows-x86_64.7z."""
    if nightly:
        raise RuntimeError("RetroArch nightlies aren't supported yet; use stable")
    listing = get_text(RETROARCH_STABLE)
    versions = {tuple(int(x) for x in v.split(".")) for v in re.findall(r"/stable/(\d+(?:\.\d+)+)/", listing)}
    if not versions:
        raise RuntimeError("couldn't find any RetroArch versions on the buildbot")
    ver = ".".join(map(str, max(versions)))
    assets = []
    for folder, os_name, label in RETROARCH_PLATFORMS:
        try:
            page = get_text(f"{RETROARCH_STABLE}{ver}/{folder}")
        except Exception as e:
            print(f"    (no {label} folder for {ver}: {e})")
            continue
        prefix = f"/stable/{ver}/{folder}"
        for f in dict.fromkeys(re.findall(rf'href="{re.escape(prefix)}([^"/?#]+)"', page)):
            f = urllib.parse.unquote(f)
            stem, _, ext = f.partition(".")
            kind = re.sub(r"Win(?:32|64)-", "", stem.replace("RetroArch", "")).strip("_-")
            name = f"RetroArch-{ver}-{label}" + (f"-{kind}" if kind else "") + f".{ext}"
            assets.append(Asset(name, f"{RETROARCH_STABLE}{ver}/{folder}{urllib.parse.quote(f)}", os_name,
                                extra="cores" if "cores" in kind.lower() else ""))
    if not assets:
        raise RuntimeError(f"no RetroArch {ver} builds found on the buildbot")
    return Release(ver, ver + "|" + ",".join(sorted(a.name for a in assets)), assets)


FETCHERS = {"github": fetch_github, "page": fetch_page, "page_versions": fetch_page_versions,
            "nightly_link": fetch_nightly_link, "retroarch": fetch_retroarch, "forgejo": fetch_forgejo, "gitlab": fetch_gitlab,
            "sourceforge": fetch_sourceforge, "static": fetch_static, "mednafen": fetch_mednafen,
            "redream": fetch_redream, "yabause": fetch_yabause, "dolphin": fetch_dolphin, "pj64": fetch_pj64}

# Sources whose fetcher has a real nightly / pre-release channel (the others refuse it).
NIGHTLY_SOURCES = {"github", "forgejo", "dolphin", "redream", "yabause"}


def fetch_release(cfg, nightly):
    """The source's latest release, with the Flathub installer added (stable only) -
    exactly what process() works from. None if the source has nothing configured."""
    rel = FETCHERS[cfg["source"]](cfg, nightly)
    if rel is not None and not nightly:
        add_flathub(cfg, rel)
    return rel


def asset_rel_path(cfg, a, nightly):
    """Where a file goes, relative to the emulator folder: [<OS>/][nightly/][extras/<type>/]<file>."""
    parts = ([a.os] if SETTINGS["layout"] == "by_os" else []) \
        + ([cfg.get("nightly_dir", "nightly")] if nightly else []) \
        + (["extras", EXTRA_DIRS[a.extra]] if a.extra else []) + [safe_name(a.name)]
    return "/".join(parts)


INACTIVE_DAYS = 730          # no release for this long = shown as inactive (2 years)


def project_archived(cfg):
    """True if the project's repository is archived (read-only for good: no more releases),
    False if not, None if this source can't tell (download pages, SourceForge...)."""
    src, repo = cfg.get("source"), cfg.get("repo") or (cfg.get("repos") or [""])[0]
    if not repo or "/" not in repo:
        return None
    if src in ("github", "nightly_link"):
        return bool(get_json(f"https://api.github.com/repos/{repo}").get("archived"))
    if src == "forgejo" and cfg.get("host"):
        return bool(get_json(f"{cfg['host'].rstrip('/')}/api/v1/repos/{repo}").get("archived"))
    if src == "gitlab" and cfg.get("host"):
        project = urllib.parse.quote(repo, safe="")
        return bool(get_json(f"{cfg['host'].rstrip('/')}/api/v4/projects/{project}").get("archived"))
    return None


def days_since(date):
    """Whole days since a YYYY-MM-DD date, or None if it can't be read."""
    try:
        return (datetime.now() - datetime.strptime(date[:10], "%Y-%m-%d")).days
    except (TypeError, ValueError):
        return None


def project_page(cfg):
    """The project's own page: its GitHub / Forgejo / GitLab repository, SourceForge project or
    website - or "" if none is known."""
    src, repo = cfg.get("source"), cfg.get("repo") or (cfg.get("repos") or [""])[0]
    if src in ("github", "nightly_link") and repo:
        return f"https://github.com/{repo}"
    if src in ("forgejo", "gitlab") and cfg.get("host") and repo:
        return f"{cfg['host'].rstrip('/')}/{repo}"
    if src == "sourceforge" and cfg.get("project"):
        return f"https://sourceforge.net/projects/{cfg['project']}/"
    return cfg.get("homepage") or release_page(cfg)


def release_page(cfg):
    """A web page with the emulator's releases / release notes, or "" if none is known."""
    src = cfg.get("source")
    if src == "github" and (cfg.get("repo") or cfg.get("repos")):
        return f"https://github.com/{cfg.get('repo') or cfg['repos'][0]}/releases"
    if src in ("forgejo", "gitlab") and cfg.get("host"):
        return f"{cfg['host'].rstrip('/')}/{cfg['repo']}/{'-/' if src == 'gitlab' else ''}releases"
    if src == "sourceforge" and cfg.get("project"):
        return f"https://sourceforge.net/projects/{cfg['project']}/files/"
    if src == "nightly_link" and cfg.get("repo"):
        return f"https://github.com/{cfg['repo']}/actions"
    known = {"dolphin": "https://dolphin-emu.org/download/",
             "pj64": "https://www.pj64-emu.com/public-releases",
             "mednafen": "https://mednafen.github.io/releases/",
             "redream": "https://redream.io/download",
             "yabause": "https://yabause.org/download/",
             "retroarch": "https://www.retroarch.com/?page=platforms"}
    if src in known:
        return known[src]
    if cfg.get("page"):
        return cfg["page"]
    return cfg.get("homepage", "")


# --------------------------------------------------------------------------
# Emulator definitions as data (definitions/emulators.json in the project repo).
# The GUI can download an updated list, so a moved download page can be fixed for
# everyone without a new release. It is plain JSON - checked here key by key, never
# run as code - and it can only add or change entries, not remove them.
# --------------------------------------------------------------------------
DEFINITIONS_SCHEMA = 1
DEFINITION_KEYS = {"name", "source", "systems", "repo", "repos", "nightly_repo", "fallback_repo",
                   "tag", "tags", "tag_os", "exclude", "default_os", "flathub", "note", "retired",
                   "manual", "host", "project", "sf_path", "sf_version_re", "page", "link_re",
                   "os_rules", "urls", "version", "workflows", "extra_re", "about", "platforms",
                   "homepage", "icon"}
_REGEX_KEYS = ("exclude", "link_re", "sf_version_re")
_URL_KEYS = ("host", "page", "homepage")


def definitions_snapshot():
    """The built-in emulator, launcher and tool definitions as JSON-ready data."""
    def strip(c):
        return {k: v for k, v in c.items() if k in DEFINITION_KEYS}
    data = {"schema": DEFINITIONS_SCHEMA,
            "emulators": {k: strip(c) for k, c in EMULATORS.items() if not c.get("custom")}}
    for side in SIDE_LISTS.values():          # "launchers", "tools"
        data[side["sel"]] = {k: strip(c) for k, c in side["table"].items() if not c.get("custom")}
    return data


def _plain(v, depth=0):
    """True for JSON-plain values (strings, numbers, booleans, lists / objects of them)."""
    if depth > 4:
        return False
    if v is None or isinstance(v, (str, bool, int, float)):
        return True
    if isinstance(v, (list, tuple)):
        return all(_plain(x, depth + 1) for x in v)
    if isinstance(v, dict):
        return all(isinstance(k, str) and _plain(x, depth + 1) for k, x in v.items())
    return False


def validate_definition(cfg):
    """None if `cfg` is a usable emulator / launcher definition, else what's wrong with it."""
    if not isinstance(cfg, dict):
        return "not an object"
    unknown = set(cfg) - DEFINITION_KEYS
    if unknown:
        return "unknown keys: " + ", ".join(sorted(unknown))
    if not isinstance(cfg.get("name"), str) or not cfg["name"].strip():
        return "no name"
    if cfg.get("source") not in FETCHERS:
        return f"unknown source {cfg.get('source')!r}"
    if not all(_plain(v) for v in cfg.values()):
        return "values must be plain text / numbers / lists"
    urls = [cfg[k] for k in _URL_KEYS if k in cfg]
    if cfg.get("icon"):                      # "" = no logo
        urls.append(cfg["icon"])
    for u in cfg.get("urls") or []:
        urls.append(u.get("url") if isinstance(u, dict) else u)
    if any(not isinstance(u, str) or not u.startswith("https://") for u in urls):
        return "every link must start with https://"
    try:
        for k in _REGEX_KEYS:
            if k in cfg:
                re.compile(cfg[k])
        for rule in cfg.get("os_rules") or []:
            if isinstance(rule, list) and rule and isinstance(rule[0], str):
                re.compile(rule[0])
        for _cat, rx in cfg.get("extra_re") or []:
            re.compile(rx)
    except (re.error, TypeError, ValueError) as e:
        return f"bad pattern: {e}"
    return None


ONLINE_EVERY = 86400       # the CLI checks the online emulator list / app version once a day


def definitions_usable(data):
    """True if a downloaded (or cached) emulator list is for this version of Emu Tracker:
    not too new (min_app_version) and not older than this version ("app_version", the version
    it was exported from). An older list would undo this version's own changes - e.g. a list
    from 1.5.0 has none of 1.6.0's logo links - so this version's built-in list is used instead.
    Lists from before 1.6.1 have no "app_version" and are always older."""
    if not isinstance(data, dict):
        return False
    mine = version_tuple(app_version())
    return (version_tuple(data.get("min_app_version", "0")) <= mine
            and version_tuple(str(data.get("app_version", "0"))) >= mine)


def use_definitions(data):
    """Apply a downloaded emulator list if this version can use it. Returns (added, changed)."""
    if not definitions_usable(data):
        return [], []
    try:
        added, changed, problems = apply_definitions(data)
    except ValueError as e:
        print(f"(emulator list ignored: {e})")
        return [], []
    for p in problems:
        print(f"(emulator list: skipped {p})")
    return added, changed


def load_cached_definitions():
    """The emulator list last downloaded (by the app or the CLI), from the app's cache."""
    try:
        use_definitions(json.loads((app_dirs()[1] / "definitions.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass


def check_online(force=False):
    """Once a day (like the app): fetch the online emulator list - fixes for moved download
    pages reach you without a new version - and say if a newer Emu Tracker is out."""
    repo, cache = app_repo(), app_dirs()[1]
    stamp = cache / "cli_online_check"
    try:
        if not repo or (not force and time.time() - stamp.stat().st_mtime < ONLINE_EVERY):
            return
    except OSError:
        pass                                  # never checked
    try:
        text = get_text(f"https://raw.githubusercontent.com/{repo}/main/definitions/emulators.json")
        data = json.loads(text)
        added, changed = use_definitions(data)
        cache.mkdir(parents=True, exist_ok=True)
        write_safely(cache / "definitions.json", json.dumps(data))
        if added or changed:
            print(f"Emulator list updated online: {len(added)} new, {len(changed)} changed.")
    except Exception as e:
        print(f"(couldn't check the online emulator list: {e})")
    try:
        tag = str(get_json(f"https://api.github.com/repos/{repo}/releases/latest").get("tag_name", ""))
        if tag and version_tuple(tag) > version_tuple(app_version()):
            print(f"Emu Tracker {tag.lstrip('v')} is available (you have {app_version()}): "
                  f"https://github.com/{repo}/releases/latest")
    except Exception:
        pass
    try:
        cache.mkdir(parents=True, exist_ok=True)
        stamp.touch()
    except OSError:
        pass


def apply_definitions(data):
    """Merge downloaded definitions into EMULATORS / LAUNCHERS / TOOLS (custom entries are
    never touched). Existing entries are updated in place. Returns (added, changed, problems).
    Versions before 1.3.0 read only "emulators" and "launchers", so a "tools" section is safe."""
    if not isinstance(data, dict) or data.get("schema") != DEFINITIONS_SCHEMA:
        raise ValueError("not an emulator list this version understands")
    added, changed, problems = [], [], []
    sections = [("emulators", EMULATORS, "emulator")] + \
        [(side["sel"], side["table"], kind) for kind, side in SIDE_LISTS.items()]
    for section, table, kind in sections:
        for key, cfg in (data.get(section) or {}).items():
            if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", key) or key.startswith("custom_"):
                problems.append(f"{section}/{key}: bad key")
                continue
            err = validate_definition(cfg)
            if err:
                problems.append(f"{section}/{key}: {err}")
                continue
            cfg = dict(cfg)
            if kind != "emulator":
                cfg.update(kind=kind, nightly_dir="pre-release", nightly_label="pre-release")
            cur = table.get(key)
            if cur is None:
                table[key] = cfg
                added.append(key)
            elif not cur.get("custom") and json.dumps(cur, sort_keys=True) != json.dumps(cfg, sort_keys=True):
                cur.clear()
                cur.update(cfg)          # in place: anything holding this dict sees the change
                changed.append(key)
    return added, changed, problems


# --------------------------------------------------------------------------
# Custom emulators, launchers and tools - added from the app (+ Custom) or the CLI
# (--add-github / --add-link), one file per kind in the emulators folder:
#   custom_emulators.json   custom_launchers.json   custom_tools.json
#   {"<key>": {"name": "...", "source": "github", "repo": "owner/repo", "systems": [...]},
#    "<key>": {"name": "...", "source": "static", "urls": [{"url": "...", "os": "Windows"}],
#              "version": "1.0"}}
# Launchers and tools have "about" (one line) instead of "systems". Keys start with
# "custom_", which the online list may not use, so the two never clash.
# --------------------------------------------------------------------------
CUSTOM_FILES = {"emulator": "custom_emulators.json", "launcher": "custom_launchers.json",
                "tool": "custom_tools.json"}
CUSTOM_WHAT = {"emulator": "emulator", "launcher": "launcher", "tool": "tool"}   # in messages


def table_for(kind):
    """The definitions table of a kind: EMULATORS, LAUNCHERS or TOOLS."""
    return EMULATORS if kind == "emulator" else SIDE_LISTS[kind]["table"]


def load_custom(root, kind):
    """Merge one kind's custom file (custom_emulators.json...) into its table. Entries that
    can't be used are skipped. Returns the custom entries {key: cfg}."""
    try:
        data = json.loads((Path(root) / CUSTOM_FILES[kind]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = {}
    for key, cfg in (data or {}).items():
        if not isinstance(cfg, dict) or not cfg.get("name") or cfg.get("source") not in ("github", "static"):
            continue
        if cfg["source"] == "github" and not re.fullmatch(r"[\w.-]+/[\w.-]+", cfg.get("repo", "")):
            continue
        if cfg["source"] == "static" and not cfg.get("urls"):
            continue
        cfg = dict(cfg, custom=True)
        if kind == "emulator":
            cfg["systems"] = list(cfg.get("systems") or [])
        else:                           # what the launcher / tool lists expect to find
            cfg.setdefault("about", "")
            cfg.setdefault("platforms", "")
            cfg.update(kind=kind, nightly_dir="pre-release", nightly_label="pre-release")
        good[key] = cfg
        table_for(kind)[key] = cfg
    return good


def load_custom_emulators(root):
    """Load the custom emulators, launchers and tools into their tables.
    Returns {kind: {key: cfg}}."""
    return {kind: load_custom(root, kind) for kind in CUSTOM_FILES}


def add_custom_emulator(root, cfg, kind="emulator"):
    """Add a custom emulator / launcher / tool ({"name", "source": "github", "repo"} or
    {"name", "source": "static", "urls"}) to its custom file. Returns its key; ValueError if
    the name is already used (each one gets a folder named after it)."""
    clash = [c["name"].lower() for t in (EMULATORS, LAUNCHERS, TOOLS) for c in t.values()]
    if cfg["name"].lower() in clash:
        raise ValueError(f"there is already an entry called {cfg['name']} - pick another name")
    custom = load_custom(root, kind)
    base = "custom_" + (re.sub(r"\W+", "_", cfg["name"].lower()).strip("_") or "entry")
    key, n = base, 2
    while kind_of(key)[0]:              # keys are shared by every kind (--only)
        key, n = f"{base}_{n}", n + 1
    custom[key] = dict(cfg, systems=list(cfg.get("systems") or [])) if kind == "emulator" else dict(cfg)
    save_custom(root, kind, custom)
    load_custom(root, kind)
    return key


def github_repo(text):
    """owner/repo from "owner/repo" or a GitHub link, or None."""
    text = text.strip().removesuffix(".git").rstrip("/")
    m = re.search(r"github\.com/([\w.-]+/[\w.-]+)", text) or re.fullmatch(r"([\w.-]+/[\w.-]+)", text)
    return m.group(1) if m else None


# What load_custom adds to a launcher / tool: not saved
_CUSTOM_ADDED = {"custom", "kind", "nightly_dir", "nightly_label"}


def save_custom(root, kind, custom):
    """Write one kind's custom file (what load_custom added is not saved)."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    clean = {k: {kk: vv for kk, vv in v.items() if kk not in _CUSTOM_ADDED} for k, v in custom.items()}
    write_safely(root / CUSTOM_FILES[kind], json.dumps(clean, indent=2))


# --------------------------------------------------------------------------
# Download / file management
# --------------------------------------------------------------------------
DISK_MARGIN = 500 * 1024 ** 2      # always leave this much free (500 MB)


def check_disk_space(folder, todo):
    """None if the downloads in `todo` ([(asset, rel path)]) fit on the disk holding
    `folder`, else a message saying how much is needed and free. Unpacking needs room
    for the unpacked copy too (counted as the archive size again - usually a little
    more in reality, which the safety margin covers). Downloads whose size the host
    doesn't announce count as 0."""
    need = sum(a.size or 0 for a, _ in todo)
    if SETTINGS["unpack"]:
        need += sum(a.size or 0 for a, _ in todo if archive_stem(a.name) and not a.extra)
    if not need:
        return None
    probe = folder
    while not probe.exists() and probe != probe.parent:   # first folder that exists
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if need + DISK_MARGIN <= free:
        return None
    return (f"not enough disk space: needs {human(need)} (+{human(DISK_MARGIN)} kept free), "
            f"only {human(free)} free on the drive")


def human(n):
    """A byte count in readable form, e.g. 7.3 MB."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024


def safe_name(name):
    """A filename with characters Windows doesn't allow replaced."""
    return re.sub(r'[<>:"/\\|?*]', "_", name)


def _remove(path):
    """Delete a file or a whole folder."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


ARCHIVE_SUMS = "checksums.sha256"     # in every emulator folder and _archive folder; sha256sum format


def read_sums(arch):
    """{filename: sha256} from an _archive folder's checksums.sha256."""
    sums = {}
    try:
        for line in (arch / ARCHIVE_SUMS).read_text(encoding="utf-8").splitlines():
            m = re.match(r"([0-9a-f]{64}) [ *](.+)$", line.strip())
            if m:
                sums[m.group(2)] = m.group(1)
    except OSError:
        pass
    return sums


def write_sums(arch, sums):
    """Rewrite an _archive folder's checksums.sha256 (the same format as the sha256sum
    tool, so `sha256sum -c checksums.sha256` also checks it)."""
    path = arch / ARCHIVE_SUMS
    if not sums:
        path.unlink(missing_ok=True)
        return
    write_safely(path, "".join(f"{h} *{n}\n" for n, h in sorted(sums.items())))


def archive_or_delete(path, old_version, prune, sha256=None):
    """Retire an old file or unpacked folder: delete it, or move it to _archive/ next to it.
    An archived file's SHA-256 (the one recorded when it was downloaded, or worked out
    now) is added to _archive/checksums.sha256, so --verify can check it later."""
    if not path.exists():
        return
    if prune:
        _remove(path)
        LOG.info(f"deleted {path}")
        return
    arch = path.parent / "_archive"
    arch.mkdir(exist_ok=True)
    target = arch / f"{safe_name(old_version)}__{path.name}"
    if target.exists():
        if path.is_file() and target.is_file() and target.stat().st_size == path.stat().st_size:
            _remove(target)                  # the same file archived before (e.g. after --force)
        else:                                # a different build with the same version name
            stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d_%H%M%S")
            target = arch / f"{safe_name(old_version)}_{stamp}__{path.name}"
            if target.exists():
                _remove(target)
    shutil.move(str(path), str(target))
    os.utime(target)                     # archive time = now (used by the keep-last-N limit)
    LOG.info(f"archived {path} -> {target}")
    if target.is_file():
        sums = read_sums(arch)
        sums[target.name] = sha256 or sha256_of(target)
        write_sums(arch, sums)
    prune_archive(arch)


def path_size(path):
    """Bytes used by a file, or by everything in a folder (links aren't followed)."""
    try:
        if path.is_symlink() or not path.is_dir():
            return path.lstat().st_size
    except OSError:
        return 0
    total = 0
    for dp, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return total


def folder_usage(folder):
    """(current, archived) bytes in an emulator's folder: old versions are whatever is
    inside an _archive folder, everything else counts as current."""
    current = archived = 0
    for dp, _dirs, files in os.walk(folder):
        old = "_archive" in Path(dp).relative_to(folder).parts
        for f in files:
            try:
                n = os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                continue
            if old:
                archived += n
            else:
                current += n
    return current, archived


def prune_archive(arch, keep=None, dry_run=False):
    """Keep only the newest `keep` (default SETTINGS['keep_archived']; 0 = all) versions in
    an _archive folder. Files are named '<version>__<file>', so everything with one prefix
    is one version. Returns [(version, bytes)] removed - or, with dry_run, that would be."""
    keep = SETTINGS["keep_archived"] if keep is None else keep
    if not keep or not arch.is_dir():
        return []
    groups = {}
    for p in arch.iterdir():
        groups.setdefault(p.name.split("__", 1)[0] if "__" in p.name else p.name, []).append(p)
    groups.pop(ARCHIVE_SUMS, None)       # the checksum list isn't a version
    newest_first = sorted(groups, key=lambda v: max(p.lstat().st_mtime for p in groups[v]), reverse=True)
    if not newest_first[keep:]:
        return []
    gone = [(ver, sum(path_size(p) for p in groups[ver])) for ver in newest_first[keep:]]
    if dry_run:
        return gone
    sums = read_sums(arch)
    for ver in newest_first[keep:]:
        for p in groups[ver]:
            _remove(p)
            sums.pop(p.name, None)
            LOG.info(f"removed archived {p} (keeping the last {keep} versions)")
        print(f"    (removed archived version {ver} - keeping the last {keep})")
    write_sums(arch, sums)
    return gone


def trim_archives(root, keep=None, dry_run=False):
    """Apply the keep-last-N limit to every _archive folder now - emulators, launchers and
    tools (it otherwise only runs when another old version is archived).
    Returns (versions, bytes) freed."""
    versions = freed = 0
    for arch in sorted(a for base in all_folders(root, outermost=True) for a in base.rglob("_archive")):
        if arch.is_dir() and not arch.is_symlink():
            gone = prune_archive(arch, keep, dry_run)
            versions += len(gone)
            freed += sum(n for _v, n in gone)
    return versions, freed


def show_usage(root):
    """A table of the space each emulator / launcher / tool folder uses, biggest first."""
    root = Path(root)
    rows = []
    bases = all_folders(root)
    for base in bases:
        for d in sorted(base.iterdir()):
            if d.is_dir() and not d.name.startswith((".", "_")) and d not in bases:
                cur, arch = folder_usage(d)
                if cur or arch:                   # named from the folder above: emulators/PCSX2
                    rows.append((d.relative_to(base.parent).as_posix(), cur, arch))
    if not rows:
        print(f"Nothing downloaded in {root.parent} yet.")
        return
    rows.sort(key=lambda r: r[1] + r[2], reverse=True)
    width = max(len(r[0]) for r in rows)
    print(f"{'Folder':<{width}}  {'Current':>10}  {'Old versions':>12}  {'Total':>10}")
    for name, cur, arch in rows:
        print(f"{name:<{width}}  {human(cur):>10}  {human(arch) if arch else '-':>12}  {human(cur + arch):>10}")
    cur, arch = sum(r[1] for r in rows), sum(r[2] for r in rows)
    print(f"{'All':<{width}}  {human(cur):>10}  {human(arch) if arch else '-':>12}  {human(cur + arch):>10}")


# --------------------------------------------------------------------------
# Download progress bars
# --------------------------------------------------------------------------
PROGRESS = {"enabled": None}       # None = decide automatically (terminal + ANSI support)


def _enable_ansi():
    """Turn on ANSI escape codes (cursor movement) in the Windows console."""
    if os.name != "nt":
        return os.environ.get("TERM") != "dumb"
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.GetStdHandle(-11)                     # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        return bool(k32.GetConsoleMode(handle, ctypes.byref(mode))
                    and k32.SetConsoleMode(handle, mode.value | 0x0004))  # VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        return False


def progress_wanted():
    """Whether to draw live progress bars: on in a terminal that supports them, off when
    the output goes to a file or a scheduled task, or with --no-progress.
    """
    if PROGRESS["enabled"] is None:
        PROGRESS["enabled"] = sys.stdout.isatty() and _enable_ansi()
    return PROGRESS["enabled"]


# Bar colors (ANSI): the filled part of each file's bar is blue, the Overall bar's green,
# the unfilled part dim. Set the NO_COLOR environment variable to turn colors off.
BAR_COLORS = {"file": "\033[34m", "overall": "\033[32m"}     # blue, green
DIM, RESET = "\033[2m", "\033[0m"


class _StdoutAbove:
    """Stands in for sys.stdout while bars are shown: complete lines are printed above
    the bars, which are then redrawn underneath."""
    def __init__(self, progress):
        """Wrap the real stdout; `progress` is the Progress that owns the bars."""
        self.progress, self.buf = progress, ""

    def write(self, text):
        """Print text above the progress bars instead of through them."""
        with self.progress.lock:
            self.buf += text
            if "\n" in self.buf:
                lines, self.buf = self.buf.rsplit("\n", 1)
                self.progress.print_above(lines.replace("\r", "") + "\n")
        return len(text)

    def flush(self):
        """Nothing to do: write() hands each line on straight away."""
        pass

    def isatty(self):
        """Report the real stdout's terminal status."""
        return True

    def __getattr__(self, attr):                   # encoding, fileno, ...
        """Pass anything else through to the real stdout."""
        return getattr(self.progress.real, attr)


class Progress:
    """Live progress bars for one emulator's downloads.

        PCSX2-v2.5.0-windows-x64-Qt.7z  [████████████░░░░░░░░]  61%  37.9/62.1 MB  8.4 MB/s  0:03
        Overall (2 of 3 files)          [██████████░░░░░░░░░░]  52%  72.3/139 MB

    Without a terminal (output redirected, scheduled task) or with --no-progress it
    prints one line when each file starts and one when it finishes instead."""

    def __init__(self, planned_sizes):
        """planned_sizes: the sizes of the files this emulator will download (0 = unknown),
        used for the overall bar.
        """
        self.enabled = progress_wanted()
        self.lock = threading.RLock()
        self.real = sys.stdout
        self.files = {}               # key -> {"name", "done", "total", "start", "status"}
        self.drawn = 0
        self.last_draw = 0.0
        self.planned = len(planned_sizes)
        self.planned_bytes = sum(planned_sizes) if all(planned_sizes) else 0
        self.finished_bytes = 0
        self.finished = 0
        self.color = self.enabled and not os.environ.get("NO_COLOR")   # https://no-color.org
        enc = getattr(self.real, "encoding", None) or "ascii"
        try:
            "█░".encode(enc)
            self.full, self.empty = "█", "░"
        except (UnicodeEncodeError, LookupError):
            self.full, self.empty = "#", "-"

    def __enter__(self):
        """Start showing bars; print() output now goes above them."""
        if self.enabled:
            sys.stdout = _StdoutAbove(self)
        return self

    def __exit__(self, *exc):
        """Remove the bars and put stdout back."""
        if self.enabled:
            with self.lock:
                stray = sys.stdout.buf
                self._clear()
                sys.stdout = self.real
                if stray:
                    self.real.write(stray + "\n")
                self.real.flush()
        return False

    # -- called by download_part (any thread) --
    def start(self, key, name, total, already=0):
        """A file starts (or restarts) downloading. `already` = bytes kept from an
        earlier, interrupted attempt that this download resumes from."""
        with self.lock:
            self.files[key] = {"name": name, "done": already, "base": already, "total": total,
                               "start": time.monotonic(), "status": ""}
            if not self.enabled:
                print(f"    downloading {name}" + (f" ({human(total)})" if total else "")
                      + (f" - resuming at {human(already)}" if already else ""), flush=True)
            self._draw(force=True)

    def update(self, key, nbytes):
        """`nbytes` more bytes of this file have arrived."""
        with self.lock:
            self.files[key]["done"] += nbytes
            self._draw()

    def status(self, key, text):
        """Short note shown instead of speed/ETA, e.g. while the archive is being tested."""
        with self.lock:
            self.files[key]["status"] = text
            self._draw(force=True)

    def finish(self, key, ok=True):
        """A file is done (ok=False: it failed). Prints a 'done' line with its speed."""
        with self.lock:
            f = self.files.pop(key, None)
            if f is None:
                return
            self.finished += 1
            self.finished_bytes += f["done"]
            if ok:
                secs = max(time.monotonic() - f["start"], 0.001)
                print(f"    done  {f['name']}  {human(f['done'])} in {_clock(secs)}"
                      f" ({human((f['done'] - f.get('base', 0)) / secs)}/s)", flush=True)
            self._draw(force=True)

    # -- drawing --
    def print_above(self, text):
        """Print a line above the bars (used for messages during downloads)."""
        with self.lock:
            self._clear()
            self.real.write(text)
            self._draw(force=True)

    def _clear(self):
        """Erase the bars drawn last time."""
        if self.drawn:
            self.real.write("\x1b[1A\x1b[2K" * self.drawn)
            self.drawn = 0

    def _draw(self, force=False):
        """Redraw the bars (at most a few times a second unless forced)."""
        if not self.enabled:
            return
        now = time.monotonic()
        if not force and now - self.last_draw < 0.1:
            return
        self.last_draw = now
        width = max(40, shutil.get_terminal_size((100, 20)).columns - 1)
        lines = [self._line(f, width, now) for f in self.files.values()]
        if self.planned > 1:
            lines.append(self._overall_line(width))
        self._clear()
        for line in lines:
            self.real.write(line + "\n")
        self.drawn = len(lines)
        self.real.flush()

    def _bar(self, fraction, size):
        """A bar `size` characters wide, `fraction` full."""
        filled = int(size * min(max(fraction, 0.0), 1.0))
        return "[" + self.full * filled + self.empty * (size - filled) + "]"

    # Fixed column widths, so every line's bar starts and ends in the same place and
    # nothing jumps as the numbers change:
    #   <name ...>  [bar]  pct  done/total  speed  time left
    PCT_W, PAIR_W, SPEED_W, LEFT_W = 4, 16, 11, 7       # " 42%", "1023.9/1023.9 MB"...
    TAIL_W = SPEED_W + 2 + LEFT_W                       # speed + time left, or a status note
    NAME_MAX = 48                                       # widest the file name column gets

    def _line(self, f, width, now):
        """One file's line: name, bar, % done, size done / total, speed and time left."""
        secs = max(now - f["start"], 0.001)
        speed = (f["done"] - f.get("base", 0)) / secs  # resumed bytes don't count as speed
        if f["status"]:
            tail = f["status"]
        else:
            tail = f"{human(speed) + '/s':>{self.SPEED_W}}"
            if f["total"] and speed > 0:
                tail += f"  {_clock((f['total'] - f['done']) / speed):>{self.LEFT_W}}"
        if f["total"]:
            pct = f"{f['done'] * 100 // f['total']}%"
            nums, fraction = (pct, _pair(f["done"], f["total"])), f["done"] / f["total"]
        else:                                        # size unknown: bouncing block
            nums, fraction = ("", human(f["done"])), None
        return self._fit(f["name"], fraction, nums, tail, width, "file")

    def _overall_line(self, width):
        """The overall line: files done and bytes done of everything planned."""
        done = self.finished_bytes + sum(f["done"] for f in self.files.values())
        label = f"Overall ({self.finished} of {self.planned} files done)"
        if self.planned_bytes:
            return self._fit(label, done / self.planned_bytes,
                             (f"{done * 100 // self.planned_bytes}%", _pair(done, self.planned_bytes)),
                             "", width, "overall")
        return self._fit(label, self.finished / self.planned, ("", human(done)), "", width, "overall")

    def _fit(self, label, fraction, nums, tail, width, kind="file"):
        """Lay out one line in fixed columns: label (padded or shortened), bar, then
        percentage, sizes and tail, each in a column of fixed width - so the bars of all
        lines line up. On a narrow terminal the tail (speed / time left) is dropped."""
        bar_w = 20 if width >= 120 else 12
        if fraction is None:
            pos = int(time.monotonic() * 8) % (bar_w - 3)
            bar = "[" + self.empty * pos + self.full * 3 + self.empty * (bar_w - 3 - pos) + "]"
        else:
            bar = self._bar(fraction, bar_w)
        pct, pair = nums
        right = f"{pct:>{self.PCT_W}}  {pair:>{self.PAIR_W}}"
        tail_w = self.TAIL_W
        room = width - 4 - len(bar) - 2 - len(right) - 2 - tail_w - 2
        if room < 16:                                # narrow terminal: no speed / time left
            tail_w, tail = 0, ""
            room = width - 4 - len(bar) - 2 - len(right) - 2
        room = max(min(room, self.NAME_MAX), 8)       # names column: never wider than NAME_MAX
        label = label if len(label) <= room else label[:room - 3] + "..."
        line = f"    {label:<{room}}  {bar}  {right}"
        if tail_w:
            line += f"  {tail[:tail_w]:<{tail_w}}"
        line = line.rstrip()[:width]
        # Colors go in last, after the layout and the cut to the terminal width (color
        # codes take no space on screen but would count as characters above).
        if self.color and bar in line:
            line = line.replace(bar, self._colored(bar, BAR_COLORS[kind]), 1)
        return line

    def _colored(self, bar, color):
        """The bar with its filled blocks in `color` and the unfilled part dim."""
        out, current = [], None
        for ch in bar:
            want = color if ch == self.full else DIM if ch == self.empty else None
            if want != current:
                out.append(RESET if want is None else (RESET if current else "") + want)
                current = want
            out.append(ch)
        return "".join(out) + (RESET if current else "")


def _clock(secs):
    """Seconds as m:ss or h:mm:ss."""
    secs = int(secs)
    return f"{secs // 3600}:{secs // 60 % 60:02}:{secs % 60:02}" if secs >= 3600 else f"{secs // 60}:{secs % 60:02}"


def _pair(done, total):
    """'37.9/62.1 MB' - both numbers in the unit of the total."""
    t = human(total)
    unit = t.split()[-1]
    scale = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3}[unit]
    return f"{done / scale:.1f}/{t}"


class DownloadInterrupted(RuntimeError):
    """The connection dropped partway through. The .part file is kept, so the next run
    carries on from where this one stopped."""


DOWNLOAD_ATTEMPTS = 3        # connection drops survived (by resuming) within one run


def _part_paths(dest_dir, asset):
    """'<name>.part' (the partial download) and '<name>.part.json' (which file it is)."""
    part = dest_dir / (safe_name(asset.name) + ".part")
    return part, part.with_name(part.name + ".json")


def _hash_file(path, algos=("sha256",)):
    """Hash objects for `algos`, already fed with the whole file at `path`."""
    hashers = {a: hashlib.new(a) for a in algos}
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            for h in hashers.values():
                h.update(chunk)
    return hashers


def sha256_of(path):
    """SHA-256 of a file, as lowercase hex."""
    return _hash_file(path)["sha256"].hexdigest()


def download_part(asset, dest_dir, progress):
    """Download one asset to '<name>.part', verify it, and return (part path, SHA-256).
    The caller moves the file into place.

    Resuming: if the connection drops, the download carries on from where it stopped
    (up to DOWNLOAD_ATTEMPTS times in this run). If it still can't finish, the .part file
    is kept together with '<name>.part.json', which records exactly which upload it is
    (URL + the host's file signature). The next run resumes it - but only if the host
    still offers that very same upload; otherwise it starts again from zero.

    Checks once the file is complete, in order: not a web page, size = announced size,
    the host's checksum when it gives one (GitHub SHA-256, SourceForge MD5), and archive
    integrity (.zip / .7z / .tar.*). A failed check deletes the .part file and raises."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    part, meta = _part_paths(dest_dir, asset)
    ident = {"url": asset.url, "sig": asset.sig, "size": asset.size}
    algo, _, expected = asset.digest.partition(":")
    algos = ["sha256"] + ([algo] if expected and algo != "sha256" and algo in hashlib.algorithms_available else [])

    # Step 1: decide whether a .part left by an earlier run can be resumed. Only when it
    # is for this exact upload (same URL and signature); a file without a signature can't
    # be proven to be the same, so it starts again.
    if part.exists():
        try:
            same = json.loads(meta.read_text()) == ident and bool(asset.sig)
        except (OSError, ValueError):
            same = False
        if not same:
            part.unlink()
    if not part.exists():
        meta.unlink(missing_ok=True)

    key, started, total = str(part), False, asset.size
    try:
        # Step 2: download, resuming after each dropped connection.
        for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
            have = part.stat().st_size if part.exists() else 0
            if have and total and have >= total:
                break                                   # finished already; just verify it
            try:
                with http_open(asset.url, timeout=120,
                               extra_headers={"Range": f"bytes={have}-"} if have else None) as r:
                    resumed = have > 0 and r.status == 206
                    if have and not resumed:
                        have = 0                        # the server ignored the range: start over
                    if resumed:
                        # "Content-Range: bytes <first>-<last>/<total>" says which part was sent.
                        # It must start exactly where the saved part ends; anything else (or no
                        # such line) would join two pieces that don't fit - start over instead.
                        m = re.match(r"\s*bytes\s+(\d+)-\d+/(\d+|\*)\s*$",
                                     r.headers.get("Content-Range", ""), re.I)
                        if not m or int(m.group(1)) != have:
                            progress.print_above(f"    ({asset.name}: the server didn't resume "
                                                 f"at the right place - starting again)")
                            part.unlink(missing_ok=True)
                            continue
                        total = int(m.group(2)) if m.group(2) != "*" else total
                    else:
                        total = int(r.headers.get("Content-Length") or asset.size or 0)
                    ctype = r.headers.get("Content-Type", "").lower()
                    progress.start(key, asset.name, total, already=have)
                    started = True
                    meta.write_text(json.dumps(ident))
                    with open(part, "ab" if resumed else "wb") as f:
                        first = True
                        while chunk := r.read(1024 * 256):
                            if first:
                                first = False
                                if not resumed and looks_like_web_page(asset.name, ctype, chunk):
                                    raise RuntimeError("the server sent a web page instead of the file "
                                                       "(moved, rate-limited, or needs a login?)")
                            f.write(chunk)
                            progress.update(key, len(chunk))
                done = part.stat().st_size
                if total and done < total:
                    raise ConnectionError("the connection closed early")
                break
            except urllib.error.HTTPError as e:
                if e.code == 416 and have:              # "range not satisfiable": start over
                    part.unlink(missing_ok=True)
                    continue
                raise
            except (OSError, http.client.HTTPException) as e:     # dropped / timed out
                have = part.stat().st_size if part.exists() else 0
                where = f"{human(have)}" + (f" of {human(total)}" if total else "")
                if attempt == DOWNLOAD_ATTEMPTS:
                    raise DownloadInterrupted(f"interrupted at {where} ({e}); "
                                              f"run again to resume from there") from None
                progress.print_above(f"    ({asset.name}: connection lost at {where} - "
                                     f"resuming, attempt {attempt + 1} of {DOWNLOAD_ATTEMPTS})")
                time.sleep(3)

        # Step 3: verify the complete file.
        if not part.exists():      # the last try had to throw the part away (bad resume, 416)
            raise RuntimeError("the server couldn't resume the download - run again to start it afresh")
        done = part.stat().st_size
        if total and done != total:
            raise RuntimeError(f"incomplete download ({human(done)} of {human(total)})")
        if started:
            progress.status(key, "verifying...")
        hashers = _hash_file(part, algos)
        if expected and hashers[algo if algo in hashers else "sha256"].hexdigest() != expected.lower():
            raise RuntimeError(f"{algo.upper()} checksum mismatch - the file is corrupt or was changed")
        test_archive(part, asset.name)
    except DownloadInterrupted:
        if started:
            progress.finish(key, ok=False)
        raise                                          # keep .part + .part.json for next run
    except BaseException:
        if started:
            progress.finish(key, ok=False)
        part.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        raise
    if not started:                                    # finished in an earlier run
        progress.start(key, asset.name, total, already=part.stat().st_size)
    progress.finish(key)
    meta.unlink(missing_ok=True)
    return part, hashers["sha256"].hexdigest()


WEB_PAGE_EXTS = (".html", ".htm", ".flatpakref", ".xml", ".json", ".txt")


def looks_like_web_page(name, content_type, first_chunk):
    """True if a download meant to be a program/archive is really an HTML page
    (an error, login or 'download will start shortly' page)."""
    if name.lower().endswith(WEB_PAGE_EXTS):
        return False
    head = first_chunk[:512].lstrip().lower()
    return "text/html" in content_type or head.startswith((b"<!doctype html", b"<html", b"<head"))


def saved_web_page(path):
    """True if a file already on disk is really an HTML page (see looks_like_web_page)."""
    try:
        with open(path, "rb") as f:
            return looks_like_web_page(path.name, "", f.read(512))
    except OSError:
        return False


def test_archive(path, name):
    """Read an archive all the way through to catch truncated or corrupt downloads.
    Formats Python can't read here (.7z without 7-Zip/py7zr, .tar.zst before Python
    3.14) are skipped with a note rather than failed."""
    n = name.lower()
    try:
        if n.endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                bad = z.testzip()
            if bad:
                raise RuntimeError(f"damaged file inside the archive: {bad}")
        elif n.endswith(".7z"):
            _test_7z(path, name)
        elif archive_stem(name):          # .tar and compressed tarballs
            if n.endswith(".tar.zst") and sys.version_info < (3, 14):
                print(f"    (can't test {name}: .tar.zst needs Python 3.14+)")
                return
            with tarfile.open(path) as tf:
                for m in tf:
                    if m.isfile():
                        with tf.extractfile(m) as fh:
                            while fh.read(1024 * 1024):
                                pass
    except RuntimeError as e:
        raise RuntimeError(f"archive test failed: {e}")
    except Exception as e:          # BadZipFile, tarfile.ReadError, EOFError, zlib/lzma errors...
        raise RuntimeError(f"archive test failed: {type(e).__name__}: {e}")


def _unsupported_method(err):
    """True if a .7z error only means the tool can't read this compression method (e.g. the
    ARM64 filter that 7-Zip 23+ uses for ARM builds) - not that the file is damaged."""
    text = f"{type(err).__name__} {err}" if isinstance(err, BaseException) else str(err)
    return bool(re.search(r"Unsupported\s*(Compression)?\s*Method|unsupported compression", text, re.I))


def _test_7z(path, name):
    """Test a .7z file: with 7-Zip if installed (fast, knows every method in 7-Zip 23+),
    else with py7zr. A compression method neither can read is noted, not failed - the
    download itself was complete and matched the size (and checksum) the host gave."""
    exe = _find_7z()
    if exe:
        # 7-Zip picks the format from the content, so the .part name is fine
        r = subprocess.run([exe, "t", "-t7z", str(path)], capture_output=True, text=True,
                           env=child_env())
        if r.returncode == 0:
            return
        out = (r.stderr.strip() or r.stdout.strip())
        if not _unsupported_method(out):
            raise RuntimeError(out[-300:])
    try:
        import py7zr
    except ImportError:
        print(f"    (can't test {name}: " + ("it needs 7-Zip 23 or newer)" if exe else "7-Zip / py7zr not installed)"))
        return
    try:
        with py7zr.SevenZipFile(path) as z:
            if z.testzip() is not None:
                raise RuntimeError("damaged file inside the archive")
    except RuntimeError:
        raise
    except Exception as e:
        if _unsupported_method(e):
            print(f"    (can't test {name}: it uses a compression method this tool can't read - "
                  f"install 7-Zip 23 or newer (7zz) to check and unpack such files)")
            return
        raise


# --------------------------------------------------------------------------
# Unpacking (.zip / .7z / .tar.*) into a ready-to-run folder next to the download
# --------------------------------------------------------------------------
ARCHIVE_EXTS = (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tgz", ".txz", ".tar", ".zip", ".7z")


def archive_stem(name):
    """'pcsx2-v2.4.0-windows-x64.7z' -> 'pcsx2-v2.4.0-windows-x64'; None if not an archive."""
    n = name.lower()
    for ext in ARCHIVE_EXTS:
        if n.endswith(ext):
            return name[:-len(ext)]
    return None


def child_env():
    """The environment for other programs this app starts (7-Zip, kdialog/zenity, the file
    manager). A bundled build (PyInstaller: AppImage, Windows, macOS) points LD_LIBRARY_PATH,
    QT_PLUGIN_PATH, SSL_CERT_FILE... at its own folder. The system's programs then load the
    bundle's older libraries and don't start at all (Arch's 7-Zip: "CXXABI_1.3.15 not found"),
    so every .7z check failed in the AppImage. Here each such setting goes back to what it
    was before the bundle changed it (PyInstaller keeps that in <name>_ORIG), or is removed.
    Returns None (= use the normal environment) when not running as a bundle."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not getattr(sys, "frozen", False) or not bundle:
        return None
    env = {}
    for name, value in os.environ.items():
        if name.startswith("_PYI_") or name.endswith("_ORIG"):
            continue
        if bundle in value:
            value = os.environ.get(name + "_ORIG")
            if not value:
                continue
        env[name] = value
    return env


def _find_7z():
    """Path of a 7-Zip program (7z / 7za / 7zz), or None."""
    for exe in ("7zz", "7z", "7za"):
        if shutil.which(exe):
            return shutil.which(exe)
    for exe in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe",
                "/opt/homebrew/bin/7zz", "/opt/homebrew/bin/7z", "/usr/local/bin/7zz", "/usr/local/bin/7z"):
        if os.path.exists(exe):
            return exe
    return None


def _inside(base, target):
    """True if `target` is inside folder `base` (protects against archives with '../' paths)."""
    base, target = os.path.realpath(base), os.path.realpath(target)
    return target == base or target.startswith(base + os.sep)


def _7z_names(exe, file):
    """The paths inside a .7z, as the 7-Zip program lists them (before anything is unpacked)."""
    r = subprocess.run([exe, "l", "-slt", "-ba", str(file)], capture_output=True, text=True,
                       errors="replace", env=child_env())
    if r.returncode:
        raise RuntimeError("7-Zip couldn't list the archive: " + (r.stderr.strip() or r.stdout.strip())[-300:])
    # -slt prints one "Path = <name>" line per entry; -ba leaves out the archive's own header
    return [line[7:] for line in r.stdout.splitlines() if line.startswith("Path = ")]


def _check_links(dest):
    """After unpacking: refuse the archive if it made a link that points outside `dest`
    (a later entry could otherwise be written through it to somewhere else)."""
    for dirpath, dirnames, filenames in os.walk(dest):
        for name in dirnames + filenames:
            p = os.path.join(dirpath, name)
            if os.path.islink(p) and not _inside(dest, p):
                raise RuntimeError(f"unsafe link in archive: {os.path.relpath(p, dest)} -> {os.readlink(p)}")


def extract_archive(file, dest):
    """Unpack a .zip / .7z / .tar.* file into `dest`, refusing entries that would land
    outside it. .7z needs py7zr or a 7-Zip program.
    """
    n = file.name.lower()
    if n.endswith(".zip"):
        with zipfile.ZipFile(file) as z:
            members = z.infolist()
            for m in members:
                if not _inside(dest, dest / m.filename):
                    raise RuntimeError(f"unsafe path in archive: {m.filename}")
            z.extractall(dest)
            if os.name != "nt":          # zipfile drops Unix permissions; restore them
                for m in members:
                    mode = (m.external_attr >> 16) & 0o777
                    if mode and not m.is_dir():
                        os.chmod(dest / m.filename, mode)
    elif n.endswith(".7z"):
        try:
            import py7zr
        except ImportError:
            py7zr = None
        exe = _find_7z()
        done = False
        if py7zr:
            try:
                with py7zr.SevenZipFile(file) as z:
                    for name in z.getnames():
                        if not _inside(dest, dest / name):
                            raise RuntimeError(f"unsafe path in archive: {name}")
                    z.extractall(dest)
                done = True
            except RuntimeError:
                raise
            except Exception as e:
                if not (exe and _unsupported_method(e)):      # 7-Zip can take over
                    if _unsupported_method(e):
                        raise RuntimeError("this .7z uses a compression method py7zr can't read - "
                                           "install 7-Zip 23 or newer (7zz) to unpack it") from None
                    raise
                for p in dest.iterdir():                     # clear anything py7zr left
                    _remove(p)
        if done:
            pass
        elif exe:
            for name in _7z_names(exe, file):       # the same check py7zr's path makes
                if not _inside(dest, dest / name):
                    raise RuntimeError(f"unsafe path in archive: {name}")
            r = subprocess.run([exe, "x", "-y", f"-o{dest}", str(file)], capture_output=True, text=True,
                               env=child_env())
            if r.returncode:
                raise RuntimeError("7-Zip failed: " + (r.stderr.strip() or r.stdout.strip())[-300:])
        else:
            raise RuntimeError("unpacking .7z needs 7-Zip installed (7z / 7zz on PATH) "
                               "or the py7zr package (pip install py7zr)")
        _check_links(dest)                          # neither py7zr nor the name check covers links
    else:
        try:
            tf = tarfile.open(file)
        except (tarfile.TarError, OSError) as e:
            raise RuntimeError(f"can't open {file.name}: {e}")
        with tf:
            if hasattr(tarfile, "data_filter"):         # Python 3.12+ (and security backports)
                tf.extractall(dest, filter="data")
            else:
                for m in tf.getmembers():
                    if not _inside(dest, dest / m.name) or m.issym() or m.islnk() and \
                            not _inside(dest, dest / m.linkname):
                        raise RuntimeError(f"unsafe path in archive: {m.name}")
                tf.extractall(dest)


def unpack(file):
    """Unpack `file` into a folder next to it, named after it. If the archive holds a
    single top-level folder, that folder's contents are used (no double nesting).
    An existing folder of that name is moved to _archive first, never overwritten."""
    stem = archive_stem(file.name)
    final = file.parent / stem
    tmp = file.parent / f".{stem}.unpacking"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    try:
        extract_archive(file, tmp)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    entries = list(tmp.iterdir())
    src = entries[0] if len(entries) == 1 and entries[0].is_dir() else tmp
    if final.exists():
        archive_or_delete(final, "replaced", prune=False)
    shutil.move(str(src), str(final))
    if src is not tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    LOG.info(f"unpacked {file} -> {final}")
    return final


# --------------------------------------------------------------------------
# Manifest (per emulator)
#
#   {"stable": {"version": ..., "key": ..., "checked": ...,
#               "files": {"Windows/foo.7z": {"key": ..., "version": ..., "sig": ...}, ...}}}
#
# Each file remembers which release it came from, so a run limited with --os or
# --linux-formats only replaces files in the folders it covers; the rest keep their
# own version until a run that includes them.
# --------------------------------------------------------------------------
def load_manifest(emu_dir):
    """An emulator folder's manifest.json as a dict ({} if missing or damaged)."""
    p = emu_dir / "manifest.json"
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            pass
    return {}


def save_manifest(emu_dir, manifest):
    """Write an emulator folder's manifest.json (and its checksums.sha256)."""
    emu_dir.mkdir(parents=True, exist_ok=True)
    write_safely(emu_dir / "manifest.json", json.dumps(manifest, indent=2))
    write_current_sums(emu_dir, manifest)


def write_current_sums(emu_dir, manifest):
    """checksums.sha256 in an emulator's folder: the current files and their SHA-256, in
    the sha256sum format with paths from that folder - so a copy of the collection can be
    checked anywhere, without this app: cd <folder> && sha256sum -c checksums.sha256
    (old versions have their own list in each _archive folder)."""
    sums = {}
    for channel in manifest:
        for rp, rec in channel_state(manifest, channel)["files"].items():
            if rec.get("sha256") and (emu_dir / rp).is_file():      # unpacked folders aren't listed
                sums[rp] = rec["sha256"]
    try:
        write_sums(emu_dir, sums)
    except OSError as e:
        print(f"    (couldn't write {emu_dir / ARCHIVE_SUMS}: {e})")


def channel_state(manifest, channel):
    """Return the channel's state, converting manifests written by older versions
    of this script (a flat "files" list plus "pending_old")."""
    st = dict(manifest.get(channel) or {})
    files = st.get("files")
    if isinstance(files, list):
        # Older keys ended in "|flathub:<ver>"; that part is no longer in the key.
        key = re.sub(r"\|flathub:[^|]*$", "", st.get("key", ""))
        recs = {rp: {"key": key, "version": st.get("version") or "old"} for rp in files}
        for rp in st.get("pending_old", []):      # old files whose replacement hadn't finished
            recs.setdefault(rp, {"key": "", "version": st.get("old_version") or "old"})
        files = recs
    st["files"] = dict(files or {})
    st.pop("pending_old", None)
    st.pop("old_version", None)
    return st


def file_group(rp, os_name=None):
    """The 'slot' a file belongs to: its OS, plus the package type on Linux (or the
    extras category). A new release only retires old files in slots it actually
    delivered new files to."""
    parts = rp.split("/")
    os_name = os_name or parts[0]
    if "extras" in parts[:-1]:           # [<OS>/][nightly/]extras/<category>/<file>
        return (os_name, "extras:" + parts[parts.index("extras") + 1])
    return (os_name, linux_format(rp) if os_name == "Linux" else "")


def record_os(rp, rec):
    """A file's OS. Records written before the folder-layout option have no "os"
    field; those files are always in an OS folder, so it is the first folder."""
    return rec.get("os") or rp.split("/", 1)[0]


def layout_path(rp, os_name, layout):
    """Where a file (or unpacked folder) belongs under `layout`."""
    rest = rp[len(os_name) + 1:] if rp.startswith(os_name + "/") else rp
    return f"{os_name}/{rest}" if layout == "by_os" else rest


def relayout(emu_dir, records, layout, dry_run):
    """Move files saved under the other folder layout to where `layout` puts them, so
    switching layout never downloads anything again. Old _archive folders stay where
    they are. Returns {new path: old path} for files a dry run did not move."""
    moved, pending, left = 0, {}, set()
    for rp in list(records):
        rec = records[rp]
        os_name = record_os(rp, rec)
        new = layout_path(rp, os_name, layout)
        if new == rp:
            rec["os"] = os_name
            continue
        src, dst = emu_dir / rp, emu_dir / new
        if new in records or dst.exists():
            print(f"    (can't move {rp} to {new}: something is already there - left in place)")
            rec["os"] = os_name
            continue
        if dry_run:
            pending[new] = rp
        elif src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            left.add(src.parent)
            unpacked = rec.get("unpacked")
            if unpacked and (emu_dir / unpacked).exists():
                new_unpacked = layout_path(unpacked, os_name, layout)
                if not (emu_dir / new_unpacked).exists():
                    shutil.move(str(emu_dir / unpacked), str(emu_dir / new_unpacked))
                    rec["unpacked"] = new_unpacked
            LOG.info(f"moved {src} -> {dst} (folder layout: {layout})")
            moved += 1
        del records[rp]
        records[new] = dict(rec, os=os_name)
    if moved:
        print(f"    (moved {moved} file(s) to the new folder layout)")
        # remove folders the move left empty (an OS folder with _archive inside stays)
        for d in sorted(left, key=lambda p: -len(p.parts)):
            while d != emu_dir and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
    if pending:
        print(f"    ({len(pending)} file(s) will move to the new folder layout on the next real run)")
    return pending


# --------------------------------------------------------------------------
# Old-version policy (ask / archive / delete)
# --------------------------------------------------------------------------
POLICY = {"mode": "ask"}   # sticky: choosing "A" or "D" at the prompt updates this


def resolve_prune(emu_name, old_version, new_version, existing):
    """Return True to delete old files, False to archive them. Asks the user if needed."""
    mode = POLICY["mode"]
    if mode == "delete":
        return True
    if mode == "archive":
        return False

    names = ", ".join(sorted(p.name for p in existing)[:4])
    more = f" (+{len(existing) - 4} more)" if len(existing) > 4 else ""
    print(f"\n  Older {emu_name} files are on disk ({old_version} -> {new_version}):")
    print(f"    {names}{more}")

    if not sys.stdin.isatty():
        print("  Non-interactive session: archiving old versions "
              "(use --old-versions delete to remove them instead).")
        return False

    print("    [a] Archive them (move to _archive/)    [d] Delete them")
    print("    [A] Archive, and don't ask again        [D] Delete, and don't ask again")
    while True:
        try:
            choice = input("  Choice [a]: ").strip() or "a"
        except EOFError:
            return False
        if choice in ("a", "A", "d", "D"):
            break
        print("  Please enter a, d, A or D.")
    if choice.isupper():
        POLICY["mode"] = "archive" if choice == "A" else "delete"
    return choice.lower() == "d"


# --------------------------------------------------------------------------
# Main logic
# --------------------------------------------------------------------------
def choose_files(assets, oses, formats):
    """Step 4 of process(): which files of a release are wanted, going by the OSes, Linux
    package types, extras and CPU types you chose. On its own so that --explain and the
    tests use exactly the rules a real run does.

    First the OS / Linux type / extras filter puts each file in a slot (one OS + package
    type, or one extras category). Then the CPU filter runs per slot. When a slot has no
    build for your CPU types (e.g. only a 32-bit Windows build), everything in it is taken
    rather than nothing - x86 runs on x64 Windows, x64 runs on Apple Silicon via Rosetta.

    Returns (why, fallbacks, not_wanted):
      why:        {id(asset): ""} for a wanted file, else why it isn't ("macOS not chosen"...)
      fallbacks:  [(OS, [file names])] - slots taken whole because no CPU type matched
      not_wanted: {extras category: number of files} for categories you didn't choose"""
    why, slots, not_wanted = {}, {}, {}
    for a in assets:
        fmt = linux_format(a.name) if a.os == "Linux" else ""
        if a.extra:                      # extra files: category chosen, OS chosen (or no OS)
            chosen = SETTINGS["retroarch_cores"] if a.extra == "cores" else a.extra in SETTINGS["extras"]
            if not chosen:
                not_wanted[a.extra] = not_wanted.get(a.extra, 0) + 1
                why[id(a)] = f"extra file ({EXTRA_DIRS.get(a.extra, a.extra)}) not chosen"
            elif a.os == "Other" or a.os in oses:
                slots.setdefault((a.os, "extras:" + a.extra), []).append(a)
            else:
                why[id(a)] = f"{a.os} not chosen"
        elif a.os not in oses:
            why[id(a)] = f"{a.os} not chosen"
        elif fmt and fmt not in formats:
            why[id(a)] = f"Linux type {fmt} not chosen"
        else:
            slots.setdefault((a.os, fmt), []).append(a)
    fallbacks = []
    for (os_name, _), items in slots.items():
        ok = {id(a) for a in items if cpu_wanted(a)}
        if not ok:
            ok = {id(a) for a in items}
            fallbacks.append((os_name, [a.name for a in items]))
        for a in items:
            why[id(a)] = "" if id(a) in ok else f"CPU type {detect_cpu(a.name)} not chosen"
    return why, fallbacks, not_wanted


def process(cfg, root, oses, formats, nightly, force, dry_run, rel=None, only=None, progress_cls=None,
            pick=None):
    """Check one emulator (or launcher / tool) for a new release and bring its folder
    up to date.

    cfg:      its entry from EMULATORS / LAUNCHERS / TOOLS
    root:     the folder its own folder goes in (folder_of(): emulators/, launchers/ or
              tools/)
    oses, formats:  the OSes and Linux package types to download
    nightly:  True for the nightly / pre-release channel
    force:    download again even if already up to date
    dry_run:  --check - report only, change nothing
    rel:      an already-fetched release (from fetch_release) - skips asking the source
    pick:     function(release) -> set of filenames, used as `only` (e.g. --this-pc)
    only:     set of asset filenames: download exactly these (OS / format / CPU filters
              are skipped - used by the GUI when you pick a file)
    progress_cls: replaces the terminal Progress bars (the GUI passes its own)

    Returns a status word for the run summary: "updated", "up to date", "update available"
    (dry run), "skipped", "failed" or "no disk space".

    The steps, in order (marked "Step N" below):
      1. Read what is on disk (manifest.json).
      2. Move files saved under the other folder layout.
      3. Ask the download source for its latest release.
      4. Choose the wanted files: OS, Linux format, extras, CPU type.
      5. Compare with what's on disk: which files are current, which to download, and
         which old files the new release replaces.
      6. Nothing new: finish here (unpacking anything still packed). Dry run: report.
      7. Check there is room on the drive.
      8. Ask whether replaced versions are archived or deleted.
      9. Download (several at once); each finished file is moved into place.
     10. If any download failed: keep the old version, stop.
     11. Retire the old version's files and save the manifest.
    The manifest is saved after every finished file, so an interrupted run loses nothing."""
    # Step 1: read what is on disk. The manifest records every file the script saved,
    # per channel: which release it came from, its SHA-256, its OS, where it was unpacked.
    channel = "nightly" if nightly else "stable"
    name = cfg["name"]
    emu_dir = root / name
    manifest = load_manifest(emu_dir)
    state = channel_state(manifest, channel)
    records = state["files"]                 # rel path -> {"key", "version", "sig", "unpacked"}

    print(f"\n== {name} ({cfg.get('nightly_label', 'nightly') if nightly else channel}) ==")
    # Step 2: files saved under the other folder layout ("in OS folders" vs "all together")
    # are moved first, and the manifest saved straight away.
    before = set(records)
    pending_moves = relayout(emu_dir, records, SETTINGS["layout"], dry_run)
    if not dry_run and set(records) != before:
        manifest[channel] = state
        save_manifest(emu_dir, manifest)
    # Step 3: ask the download source for its latest release (the fetcher for cfg["source"]
    # returns a Release: version label, change key, and the list of files).
    if cfg.get("retired"):
        print(f"  No longer available: {cfg['retired']}")
        return "skipped"
    if cfg.get("manual"):
        print(f"  Manual download: {cfg['manual']}")
        return "skipped"
    if rel is None:
        rel = fetch_release(cfg, nightly)
    if rel is None:
        return "skipped"
    if pick is not None:                 # e.g. --this-pc: choose the files once the release is known
        only = pick(rel)
        if not only:
            print(f"  No build of {rel.version} for this computer ({HOST_OS} {HOST_CPU})")
            return "skipped"
        print(f"  For this computer: {', '.join(sorted(only))}")
    stable = channel_state(manifest, "stable")
    if nightly and (cfg.get("kind") in SIDE_LISTS or SETTINGS.get("hoard")) \
            and stable.get("key") == rel.key and stable["files"]:
        # the newest release is the stable one you already have: don't save it twice
        # (launchers and tools; and every emulator in data hoard mode, where both
        # channels are kept)
        print(f"  Newest release is the stable one ({rel.version}) - nothing extra to download")
        return "up to date"

    # Step 4: choose the wanted files.
    def rel_path(a):   # where a file goes, relative to the emulator folder, always with "/"
        return asset_rel_path(cfg, a, nightly)

    if only is not None:                 # picked by hand: exactly these files
        keep_ids = {id(a) for a in rel.assets if a.name in only}
    else:                                # OS, Linux type, extras, CPU (see choose_files)
        why, fallbacks, not_wanted = choose_files(rel.assets, oses, formats)
        if not_wanted:
            print("    (extra files not selected: "
                  + ", ".join(f"{n} in {EXTRA_DIRS[c]}" for c, n in not_wanted.items())
                  + " - add them with --select)")
        for os_name, names in fallbacks:
            print(f"    (no {'/'.join(SETTINGS['cpu'])} build for {os_name}; taking {', '.join(names)})")
        keep_ids = {id(a) for a in rel.assets if not why[id(a)]}

    wanted, seen = [], set()
    for a in rel.assets:
        if id(a) not in keep_ids:
            continue
        rp = rel_path(a)
        if rp not in seen:           # never download two assets to the same path
            seen.add(rp)
            wanted.append((a, rp))
        else:
            print(f"    (skipping {a.name} for {a.os}: a file with the same name is already "
                  f"going to {rp})")
    if not wanted:
        print(f"  Latest {rel.version}: nothing available for {', '.join(oses)}")
        return "skipped"

    # Step 5: compare with what's on disk.
    # Forget files that were removed from disk by hand (they will be downloaded again).
    def on_disk(rp):
        """True if the file is there (or, in a dry run, waiting to be moved there)."""
        return (emu_dir / rp).exists() or (rp in pending_moves and (emu_dir / pending_moves[rp]).exists())
    for rp in [rp for rp in records if not on_disk(rp)]:
        del records[rp]

    # Which wanted files are already current? Same release key, or the very same upload
    # (matching sig) carried over into a newer release - e.g. one RPCS3 platform repo
    # updated but the others didn't. Those just get their record refreshed.
    todo = []
    for a, rp in wanted:
        r = records.get(rp)
        current = r is not None and (r.get("key") == rel.key or (a.sig and r.get("sig") == a.sig))
        if current and saved_web_page(emu_dir / rp):
            # e.g. PPSSPP files saved by older versions of this script, which got
            # SourceForge's "download will start shortly" page instead of the file
            print(f"    ({rp} on disk is a web page, not the real file - downloading it again)")
            LOG.warning(f"{name}: {rp} on disk was a web page; downloading again")
            current = False
            r.pop("unpacked", None)
        if current and not force:
            records[rp] = dict(r, key=rel.key, version=rel.version, sig=a.sig, os=a.os)   # keeps "sha256"
        else:
            todo.append((a, rp))

    # Old files: from another release, in a slot (OS / Linux format) this release delivers to.
    groups = {file_group(rp, a.os) for a, rp in wanted}
    old = [rp for rp, r in records.items()
           if r.get("key") != rel.key and file_group(rp, record_os(rp, r)) in groups]
    if only is not None:
        # Hand-picked files only replace older files of the same CPU type in their slot,
        # e.g. downloading the arm64 build leaves your older x64 build alone.
        picked = {(file_group(rp, a.os), detect_cpu(a.name)) for a, rp in wanted}
        old = [rp for rp in old
               if (file_group(rp, record_os(rp, records[rp])), detect_cpu(rp.rsplit("/", 1)[-1])) in picked]

    # Current downloads that still need unpacking (unpacking was just switched on, or the
    # unpacked folder was removed).
    todo_rps = {rp for _, rp in todo}
    to_unpack = [rp for _, rp in wanted
                 if SETTINGS["unpack"] and rp not in todo_rps and archive_stem(rp)
                 and not file_group(rp)[1].startswith("extras:")
                 and not (records[rp].get("unpacked") and (emu_dir / records[rp]["unpacked"]).exists())]

    def write_state():
        """Save this channel's state (release, files, time of check) to manifest.json."""
        manifest[channel] = {"version": rel.version, "key": rel.key, "files": records,
                             "checked": datetime.now(timezone.utc).isoformat()}
        save_manifest(emu_dir, manifest)

    def try_unpack(rp):
        """Unpack a downloaded archive next to it; a failure is reported, not fatal."""
        try:
            folder = unpack(emu_dir / rp)
        except Exception as e:
            print(f"    (couldn't unpack {rp.rsplit('/', 1)[-1]}: {e})")
            LOG.warning(f"{name}: couldn't unpack {rp}: {e}")
            return
        records[rp]["unpacked"] = folder.relative_to(emu_dir).as_posix()
        print(f"    unpacked -> {records[rp]['unpacked']}/")

    # Step 6: nothing new to download and nothing to retire: up to date.
    if not todo and not old:
        if to_unpack and not dry_run:
            for rp in to_unpack:
                try_unpack(rp)
        elif to_unpack:
            print(f"    (would unpack {len(to_unpack)} file(s))")
        print(f"  Up to date: {rel.version}")
        if not dry_run:
            write_state()
        return "up to date"

    # Something to do. A dry run (--check) reports it and stops here.
    old_versions = sorted({records[rp].get("version") or "old" for rp in old})
    old_label = ", ".join(old_versions) or "none"
    print(f"  {'Available' if dry_run else 'Updating'}: {old_label} -> {rel.version}")
    for a, _ in todo:
        print(f"    [{a.os}] {a.name}")
    if dry_run:
        if old:
            print(f"    (would retire {len(old)} older file(s))")
        room = check_disk_space(emu_dir, todo)
        if room:
            print(f"    !! {room}")
        return "update available"

    # Step 7: make sure the downloads fit on the disk before starting any of them.
    room = check_disk_space(emu_dir, todo)
    if room:
        print(f"  !! {room} - skipped. Free up space and run again.")
        LOG.error(f"{name}: {room}")
        return "no disk space"

    # Step 8: archive or delete the versions being replaced? (asks, unless decided already)
    prune = resolve_prune(name, old_label, rel.version, [emu_dir / rp for rp in old]) \
        if old else False

    def finish(a, rp, part):
        """Move a finished download into place (retiring the file it replaces, if it has
        the same name), record it in the manifest with its SHA-256, and unpack it."""
        prev = records.get(rp)
        prev_ver = (prev or {}).get("version") or "old"
        part, sha256 = part
        if prev and prev.get("unpacked"):
            archive_or_delete(emu_dir / prev["unpacked"], prev_ver, prune)
        final = emu_dir / rp
        if prev is not None and prev.get("key") != rel.key and final.exists():
            archive_or_delete(final, prev_ver, prune, prev.get("sha256"))   # same filename as the old version
        part.replace(final)
        if a.os == "Linux" and os.name != "nt" and not a.extra and \
                (final.name.lower().endswith(".appimage") or "." not in final.name):
            final.chmod(0o755)               # AppImages / bare Linux programs: make them runnable
        records[rp] = {"key": rel.key, "version": rel.version, "sig": a.sig, "os": a.os,
                       "sha256": sha256}
        LOG.info(f"{name}: downloaded {rp} ({rel.version})")
        if SETTINGS["unpack"] and archive_stem(rp) and not a.extra:
            try_unpack(rp)
        write_state()                # progress is saved after every file

    # Step 9: download. Each file goes to <name>.part first and is verified there
    # (download_part); finish() then moves it into place.
    failed = 0
    jobs = max(1, min(SETTINGS["jobs"], len(todo)))
    with (progress_cls or Progress)([a.size for a, _ in todo]) as progress:
        if jobs == 1:
            for a, rp in todo:
                try:
                    finish(a, rp, download_part(a, (emu_dir / rp).parent, progress))
                except Exception as e:
                    failed += 1
                    print(f"    !! failed {a.name}: {e}")
                    LOG.error(f"{name}: failed {rp}: {e}")
        else:
            # Downloads run in parallel; everything that touches the folders or the
            # manifest (finish) runs here, one file at a time.
            with ThreadPoolExecutor(jobs) as pool:
                futures = {pool.submit(download_part, a, (emu_dir / rp).parent, progress): (a, rp)
                           for a, rp in todo}
                for fut in as_completed(futures):
                    a, rp = futures[fut]
                    try:
                        finish(a, rp, fut.result())
                    except Exception as e:
                        failed += 1
                        print(f"    !! failed {a.name}: {e}")
                        LOG.error(f"{name}: failed {rp}: {e}")

    for rp in to_unpack:
        try_unpack(rp)

    # Step 10: if anything failed, the old version stays: a half-updated emulator is
    # worse than an old one. The next run retries (and resumes partial downloads).
    if failed:
        print(f"  {failed} file(s) failed. Older files were kept; run again to retry.")
        write_state()
        return "failed"

    # Step 11: everything for the new release is in place: now retire the old version.
    for rp in old:
        r = records.get(rp)
        if r is not None and r.get("key") != rel.key:      # not replaced in place above
            if r.get("unpacked"):
                archive_or_delete(emu_dir / r["unpacked"], r.get("version") or "old", prune)
            archive_or_delete(emu_dir / rp, r.get("version") or "old", prune, r.get("sha256"))
            del records[rp]
    write_state()
    print(f"  Done: {rel.version} ({len(wanted)} file(s))")
    LOG.info(f"{name} ({channel}): updated {old_label} -> {rel.version}, "
             f"{len(todo)} file(s) downloaded")
    return "updated"


# --------------------------------------------------------------------------
# --verify: check every downloaded and archived file against its recorded SHA-256
# --------------------------------------------------------------------------
def verify_all(root, kinds=None):
    """Check every file the script has downloaded - current versions (checksums kept in
    each manifest.json) and archived ones (_archive/checksums.sha256) - and report
    files that are missing or whose contents changed. Files with no checksum yet
    (downloaded by older versions of this script, or placed in _archive by hand) get
    one recorded now, so later checks cover them. kinds: only these ("emulator",
    "launcher", "tool" - the app's per-tab button); None = all of them.
    Returns True if nothing is wrong."""
    ok = changed = missing = recorded = 0
    problems = []
    if kinds is None:
        bases, skip = all_folders(root, outermost=True), []
    else:
        # the chosen kinds' folders; another kind's folder inside one of them is left out
        bases = [f for f in dict.fromkeys(folder_of(root, k) for k in kinds) if f.is_dir()]
        skip = [folder_of(root, k) for k in ["emulator", *SIDE_LISTS] if k not in kinds]
        skip = [f for f in skip if f not in bases]
    # each manifest, with the folder its names are shown from (emulators/PCSX2, launchers/ES-DE);
    # not those in a skipped folder that sits inside the folder being searched
    manifests = [(m, base.parent) for base in bases for m in sorted(base.rglob("manifest.json"))
                 if not any(base in f.parents and f in m.parents for f in skip)]
    what = "emulator / launcher / tool" if kinds is None else \
        " / ".join({"emulator": "emulator", "launcher": "launcher", "tool": "tool"}[k] for k in kinds)
    print(f"Verifying files in {len(manifests)} {what} folder(s)\n")
    for mpath, top in manifests:
        emu_dir = mpath.parent
        label = emu_dir.relative_to(top).as_posix()
        manifest = load_manifest(emu_dir)
        n_ok = n_bad = 0
        dirty = False
        # current files: checksums in the manifest
        for channel in list(manifest):
            st = channel_state(manifest, channel)
            for rp, rec in st["files"].items():
                path = emu_dir / rp
                if not path.is_file():
                    missing += 1
                    n_bad += 1
                    problems.append(f"MISSING  {label}/{rp}")
                    continue
                h = sha256_of(path)
                if not rec.get("sha256"):
                    rec["sha256"] = h
                    recorded += 1
                    dirty = True
                elif rec["sha256"] != h:
                    changed += 1
                    n_bad += 1
                    problems.append(f"CHANGED  {label}/{rp}")
                    continue
                ok += 1
                n_ok += 1
            manifest[channel] = st
        if dirty:
            save_manifest(emu_dir, manifest)
        else:
            write_current_sums(emu_dir, manifest)      # (collections from before this list existed)
        # archived files: checksums.sha256 in each _archive folder
        for arch in sorted(d for d in emu_dir.rglob("_archive") if d.is_dir()):
            sums, new = read_sums(arch), False
            for name in sorted(set(sums) - {f.name for f in arch.iterdir()}):
                missing += 1
                n_bad += 1
                problems.append(f"MISSING  {arch.relative_to(top).as_posix()}/{name}")
            for f in sorted(arch.iterdir()):
                if not f.is_file() or f.name == ARCHIVE_SUMS:
                    continue                    # unpacked folders aren't checked
                h = sha256_of(f)
                if f.name not in sums:
                    sums[f.name], new = h, True
                    recorded += 1
                elif sums[f.name] != h:
                    changed += 1
                    n_bad += 1
                    problems.append(f"CHANGED  {arch.relative_to(top).as_posix()}/{f.name}")
                    continue
                ok += 1
                n_ok += 1
            if new:
                write_sums(arch, sums)
        print(f"  {label:<40} {n_ok} OK" + (f", {n_bad} problem(s)" if n_bad else ""))

    print(f"\nChecked {ok + changed} file(s): {ok} OK, {changed} changed, {missing} missing.")
    if recorded:
        print(f"Recorded checksums for {recorded} file(s) that didn't have one yet "
              f"(they are checked from now on).")
    if problems:
        print("\nProblems:")
        for line in problems:
            print(f"  {line}")
        print("\nCHANGED = the file's contents are not what was downloaded (disk error or the file was")
        print("edited/replaced). MISSING = the file was deleted or moved. To download a current version")
        print("again, delete the damaged file and run the script; archived versions can't be re-downloaded")
        print("by the script.")
    LOG.info(f"verify: {ok} OK, {changed} changed, {missing} missing, {recorded} newly recorded")
    for line in problems:
        LOG.warning(f"verify: {line}")
    return not problems


# --------------------------------------------------------------------------
# Source health: which download sources keep failing (saved in source_status.json)
# --------------------------------------------------------------------------
STATUS_FILE = "source_status.json"
FAIL_ALERT = 3                   # this many failed runs in a row = flagged as "keeps failing"
NOT_SOURCE_PROBLEMS = ("no disk space",)


def load_status(root):
    """{"<kind>:<name>:<channel>": {"fails", "since", "error", "last_ok"}} from source_status.json."""
    try:
        return json.loads((root / STATUS_FILE).read_text())
    except (OSError, ValueError):
        return {}


def status_key(cfg, nightly):
    """The source_status.json key for a source: '<kind>:<name>:<channel>'."""
    return f"{cfg.get('kind', 'emulator')}:{cfg['name']}:{'nightly' if nightly else 'stable'}"


# Sources are checked in parallel; each check reads source_status.json, changes its own
# entry and writes the file back. Taking turns stops one check overwriting another's result.
_STATUS_LOCK = threading.Lock()


def record_status(root, cfg, nightly, status, error=""):
    """Remember whether this check of a source worked. A success resets the count; each
    failure adds one. Entries without a source (manual / retired) and failures that
    aren't the source's fault (disk full) are left alone."""
    if cfg.get("manual") or cfg.get("retired") or status in NOT_SOURCE_PROBLEMS:
        return
    with _STATUS_LOCK:
        _record_status(root, cfg, nightly, status, error)


def _record_status(root, cfg, nightly, status, error):
    """record_status's work, done while holding _STATUS_LOCK."""
    data = load_status(root)
    key = status_key(cfg, nightly)
    st = data.get(key, {})
    now = datetime.now().isoformat(timespec="seconds")
    if status == "failed":
        st["fails"] = st.get("fails", 0) + 1
        st.setdefault("since", now)
        st["error"] = (error or "a download failed - see emutracker.log")[:300]
    else:
        st = {"fails": 0, "last_ok": now}
    data[key] = st if st.get("fails") else {"fails": 0, "last_ok": st.get("last_ok", now)}
    try:
        write_safely(root / STATUS_FILE, json.dumps(data, indent=2))
    except OSError:
        pass


def failing_sources(root, cfgs=None):
    """[(display name, status entry)] for sources that failed FAIL_ALERT+ runs in a row,
    limited to `cfgs` ([(cfg, nightly)]) when given."""
    data = load_status(root)
    keys = None if cfgs is None else {status_key(c, n) for c, n in cfgs}
    out = []
    for key, st in sorted(data.items()):
        if st.get("fails", 0) >= FAIL_ALERT and (keys is None or key in keys):
            _kind, name, channel = key.split(":", 2)
            out.append((name + ("" if channel == "stable" else f" ({channel})"), st))
    return out


def report_failing(root, cfgs):
    """Print the sources in this run that keep failing, with their last error."""
    bad = failing_sources(root, cfgs)
    if not bad:
        return
    print(f"\n!! These download sources have failed {FAIL_ALERT} or more runs in a row - the project")
    print("   may have moved its downloads, been taken down, or changed its website:")
    for name, st in bad:
        print(f"   - {name}: {st['fails']} runs since {st.get('since', '?')[:10]}"
              + (f", last worked {st['last_ok'][:10]}" if st.get("last_ok") else ""))
        print(f"       last error: {_clip(st.get('error', '?'), 100)}")
    LOG.warning("sources failing repeatedly: " + ", ".join(n for n, _ in bad))


def list_local(root):
    """--list: what is on disk for every emulator, launcher and tool, and any failing sources."""
    status = load_status(root)
    for cfg in EMULATORS.values():
        _list_one(root, cfg, status)
    for kind, side in SIDE_LISTS.items():
        print(f"\n{side['title']} ({folder_of(root, kind).name}/):")
        for cfg in side["table"].values():
            _list_one(folder_of(root, kind), cfg, status)


def _list_one(root, cfg, status=None):
    """One emulator's lines for --list: versions on disk per channel and OS, plus a
    warning if its source has been failing."""
    manifest = load_manifest(root / cfg["name"])
    if not manifest:
        print(f"{cfg['name']:<18} not downloaded")
        return
    for channel in manifest:
        st = channel_state(manifest, channel)
        by_os = {}
        for rp, r in st["files"].items():
            by_os.setdefault(record_os(rp, r), set()).add(r.get("version") or "?")
        versions = "; ".join(f"{o}: {', '.join(sorted(v))}" for o, v in sorted(by_os.items()))
        label = cfg.get("nightly_label", channel) if channel == "nightly" else channel
        print(f"{cfg['name']:<18} {label:<11} checked {str(st.get('checked', '?'))[:19]}  "
              f"[{len(st['files'])} files]  {versions or st.get('version', '?')}")
        h = (status or {}).get(status_key(cfg, channel == "nightly"))
        if h and h.get("fails"):
            print(f"{'':<18} {'':<11} !! failed the last {h['fails']} run(s)"
                  + (f" - last worked {h['last_ok'][:10]}" if h.get("last_ok") else "")
                  + f": {_clip(h.get('error', '?'), 70)}")


# --------------------------------------------------------------------------
# Your selection (which emulators / OSes / Linux formats to keep updated)
#   Saved in <root>/selection.json. Change it with --select.
# --------------------------------------------------------------------------
SELECTION_FILE = "selection.json"
OS_HELP = {"Windows": "", "Linux": "", "macOS": "", "Android": "(.apk)", "iOS": "(.ipa, sideload)"}
FORMAT_HELP = {"appimage": "AppImage - single portable file, runs on most distros",
               "deb": ".deb package - Debian, Ubuntu, Mint...",
               "rpm": ".rpm package - Fedora, openSUSE...",
               "flatpak": "Flathub installer (.flatpakref) - flatpak install --from <file>",
               "archive": "tar / zip archives and plain programs (portable builds)"}


def load_selection(root):
    """Your saved choices from selection.json, cleaned up: unknown emulators and options
    dropped, defaults filled in, and "_missing" listing settings this file doesn't
    have yet (added in a newer version of the script, so they get asked).
    """
    p = root / SELECTION_FILE
    if not p.exists():
        return None
    try:
        sel = json.loads(p.read_text())
    except json.JSONDecodeError:
        print(f"  !! {p} is damaged; run with --select to choose again.")
        return None
    keep = sel.get("keep_archived", 0)
    return {"emulators": [k for k in sel.get("emulators", []) if k in EMULATORS],
            "oses": [o for o in sel.get("oses", []) if o in ALL_OSES] or list(ALL_OSES),
            "linux_formats": [f for f in sel.get("linux_formats", []) if f in LINUX_FORMATS]
                             or list(LINUX_FORMATS),
            "cpu": [c for c in sel.get("cpu", []) if c in CPU_TYPES] or list(CPU_TYPES),
            "keep_archived": keep if isinstance(keep, int) and keep > 0 else 0,
            "unpack": bool(sel.get("unpack", False)),
            "extras": [e for e in sel.get("extras", []) if e in EXTRA_TYPES],
            # older selections: the cores bundle came with the "libretro" extra
            "retroarch_cores": bool(sel.get("retroarch_cores", "libretro" in sel.get("extras", []))),
            "layout": sel.get("layout") if sel.get("layout") in LAYOUTS else "by_os",
            "ask_github_token": sel.get("ask_github_token", True) is not False,
            # launchers and tools: {key: "stable" | "prerelease" | "both"}
            **{side["sel"]: {k: v for k, v in (sel.get(side["sel"]) or {}).items()
                             if k in side["table"] and v in SIDE_VERSIONS}
               for side in SIDE_LISTS.values()},
            # settings added in later versions of this script that this file doesn't have yet
            "_missing": [k for k in NEW_SETTINGS if k not in sel]}


NEW_SETTINGS = ["layout", "cpu", "keep_archived", "unpack", "extras", "retroarch_cores", "launchers",
                "tools"]


def save_selection(root, sel):
    """Write selection.json (keys starting with _ are not saved)."""
    root.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in sel.items() if not k.startswith("_")}
    write_safely(root / SELECTION_FILE, json.dumps(clean, indent=2))


def _ask(prompt):
    """input() that returns "" instead of failing when there is no keyboard."""
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _split_tokens(text):
    """Commas separate entries when present (so 'game boy, saturn' works);
    otherwise spaces do."""
    parts = text.split(",") if "," in text else text.split()
    return [p.strip().lower() for p in parts if p.strip()]


def _numbers(tok, count):
    """'4' or '7-10' -> list of 0-based indexes, or None."""
    m = re.fullmatch(r"(\d+)\s*(?:-\s*(\d+))?", tok)
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2) or m.group(1))
    if not 1 <= a <= b <= count:
        return None
    return list(range(a - 1, b))


def _confirm(prompt):
    """Ask a yes/no question where Enter means yes."""
    return _ask(prompt).lower() in ("", "y", "yes")


def pick_emulators(current):
    """The emulator question: list every emulator with its systems, then read numbers,
    ranges, names, systems or 'all', and confirm.
    """
    keys = sorted(EMULATORS, key=lambda k: EMULATORS[k]["name"].lower())
    print("\nWhich emulators do you want to download and keep updated?\n")
    for i, k in enumerate(keys, 1):
        cfg = EMULATORS[k]
        mark = "*" if current and k in current else " "
        systems = ", ".join(cfg.get("systems") or [])
        line = f"  {mark}{i:>3}. {cfg['name']:<18} {systems}"
        print(line if len(line) <= 110 else line[:107] + "...")
    print("\n  Type numbers and ranges (1 4 7-10), emulator names (pcsx2 dolphin),")
    print("  systems (saturn, snes, game boy - use commas for names with spaces), or 'all'.")
    if current:
        print("  * = currently selected. Press Enter to keep the current selection.")
    while True:
        text = _ask("  Emulators: ")
        if not text:
            if current:
                return list(current)
            print("  Pick at least one.")
            continue
        chosen, bad = [], []
        for tok in _split_tokens(text):
            if tok == "all":
                chosen += keys
                continue
            idx = _numbers(tok, len(keys))
            if idx is not None:
                chosen += [keys[i] for i in idx]
                continue
            hit = [k for k in keys if tok in (k, EMULATORS[k]["name"].lower())]
            if not hit:          # not an emulator name: search the systems instead
                hit = [k for k in keys if any(tok in s.lower() for s in EMULATORS[k].get("systems", []))]
            if hit:
                chosen += hit
            else:
                bad.append(tok)
        if bad:
            print(f"  Didn't recognise: {', '.join(bad)}. Try again.")
            continue
        chosen = list(dict.fromkeys(chosen))
        if _confirm(f"  Download these {len(chosen)} emulator(s)? [Y/n]: "):
            return chosen


def pick_options(title, options, helps, current, allow_none=False):
    """A multiple-choice question (OSes, Linux formats, CPU types, extras): list the
    options, read numbers or names, 'all' (or 'none' when allowed).
    """
    print(f"\n{title}\n")
    for i, o in enumerate(options, 1):
        mark = "*" if o in current else " "
        print(f"  {mark}{i:>2}. {o:<10} {helps.get(o, '')}")
    print("\n  Type numbers or names, or 'all'" + (" or 'none'" if allow_none else "")
          + ". Enter keeps the * entries.")
    while True:
        text = _ask("  Choice: ")
        if not text:
            return [o for o in options if o in current]
        if allow_none and text.lower() == "none":
            return []
        chosen, bad = set(), []
        for tok in _split_tokens(text):
            idx = _numbers(tok, len(options))
            if tok == "all":
                chosen |= set(options)
            elif idx is not None:
                chosen |= {options[i] for i in idx}
            elif any(tok == o.lower() for o in options):
                chosen |= {o for o in options if o.lower() == tok}
            else:
                bad.append(tok)
        if bad:
            print(f"  Didn't recognise: {', '.join(bad)}. Try again.")
        elif not chosen:
            print("  Pick at least one.")
        else:
            return [o for o in options if o in chosen]


def handle_deselected(root, selected, table=None, what="emulators"):
    """Offer to keep / archive / delete folders of emulators (or launchers / tools) that
    are not selected. root: the folder they are in. Archived folders go to <root>/_archive/."""
    table = EMULATORS if table is None else table
    gone = [table[k]["name"] for k in table
            if k not in selected and (root / table[k]["name"]).is_dir()]
    if not gone:
        return
    print(f"\nYou have downloads for {what} you didn't select: {', '.join(gone)}")
    print(f"  [k] Keep them (just stop updating)   [a] Archive (move to {root.name}/_archive/)")
    print("  [d] Delete them                      [e] Ask for each one")
    while (choice := (_ask("  Choice [k]: ").lower() or "k")) not in ("k", "a", "d", "e"):
        print("  Please enter k, a, d or e.")
    for name in gone:
        act = choice
        if choice == "e":
            while (act := (_ask(f"  {name}: [k]eep / [a]rchive / [d]elete [k]: ").lower() or "k")) \
                    not in ("k", "a", "d"):
                pass
        folder = root / name
        if act == "a":
            dest_dir = root / "_archive"
            dest_dir.mkdir(exist_ok=True)
            dest = dest_dir / f"{name}_{datetime.now():%Y-%m-%d}"
            n = 2
            while dest.exists():
                dest = dest_dir / f"{name}_{datetime.now():%Y-%m-%d}_{n}"
                n += 1
            shutil.move(str(folder), str(dest))
            print(f"  Archived {name} -> {dest.relative_to(root)}")
        elif act == "d":
            if _ask(f"  Permanently delete {folder}? Type 'yes' to confirm: ").lower() == "yes":
                shutil.rmtree(folder)
                print(f"  Deleted {name}")
            else:
                print(f"  Kept {name}")


def pick_side(kind, current, oses):
    """{key: "stable" | "prerelease" | "both"} for the launchers (kind "launcher") or ROM
    tools (kind "tool") to keep updated."""
    side = SIDE_LISTS[kind]
    table, one = side["table"], side["one"]
    keys = sorted(table, key=lambda k: table[k]["name"].lower())
    print(f"\nWhich {side['what']} do you want? (saved in {side['dir']}/)\n")
    for i, k in enumerate(keys, 1):
        cfg = table[k]
        mark = "*" if k in current else " "
        extra = "  (manual download)" if cfg.get("manual") else ""
        print(f"  {mark}{i:>2}. {cfg['name']:<16} {cfg['platforms']:<22} {cfg['about']}{extra}")
    print("\n  Type numbers or names, 'all' or 'none'." + (" Enter keeps the * entries." if current
                                                          else " Enter = none."))
    while True:
        text = _ask(f"  {side['title']}: ")
        if not text:
            chosen = [k for k in keys if k in current]
            break
        if text.lower() == "none":
            chosen = []
            break
        chosen, bad = [], []
        for tok in _split_tokens(text):
            idx = _numbers(tok, len(keys))
            if tok == "all":
                chosen += keys
            elif idx is not None:
                chosen += [keys[i] for i in idx]
            elif (hit := [k for k in keys if tok in (k, table[k]["name"].lower())]):
                chosen += hit
            else:
                bad.append(tok)
        if bad:
            print(f"  Didn't recognise: {', '.join(bad)}. Try again.")
            continue
        chosen = [k for k in keys if k in chosen]
        if _confirm(f"  Download these {len(chosen)} {one}(s)? [Y/n]: "):
            break
    if not chosen:
        return {}

    for k in chosen:
        plat = [o.strip() for o in table[k]["platforms"].split(",") if o.strip()]
        if plat and not set(plat) & set(oses):          # (custom ones may not say)
            print(f"  Note: {table[k]['name']} is for {table[k]['platforms']}, which isn't "
                  f"one of your OSes ({', '.join(oses)}) - nothing will be downloaded for it.")
        if table[k].get("manual"):
            print(f"  Note: {table[k]['name']}: {table[k]['manual']}")

    vkeys = list(SIDE_VERSIONS)
    print(f"\nWhich versions of the {side['what']}?\n")
    for i, v in enumerate(vkeys, 1):
        print(f"   {i}. {v:<11} {SIDE_VERSIONS[v]}")

    def ask_version(prompt, default):
        """Read 1-3 or a version name (stable / prerelease / both)."""
        while True:
            t = _ask(f"{prompt} [{default}]: ").lower()
            if not t:
                return default
            if t in ("1", "2", "3"):
                return vkeys[int(t) - 1]
            hit = [v for v in vkeys if v.startswith(t) or (t in ("pre", "pre-release", "beta") and v == "prerelease")]
            if len(hit) == 1:
                return hit[0]
            print("  Please enter 1, 2 or 3.")

    prev = [current[k] for k in chosen if k in current]
    common = max(set(prev), key=prev.count) if prev else "stable"
    default = ask_version("  For all of them", common)
    result = {k: default for k in chosen}
    if len(chosen) > 1 and _ask(f"  Choose separately for some {one}s? [y/N]: ").lower() in ("y", "yes"):
        for k in chosen:
            result[k] = ask_version(f"    {table[k]['name']}", current.get(k, default))
    for k in chosen:                     # sites that list only stable releases (RomVault...)
        if table[k].get("source") not in NIGHTLY_SOURCES:
            result[k] = "stable"
    return result


def pick_retroarch_cores(current):
    """The RetroArch cores bundle question (asked only when RetroArch is selected)."""
    print("\nRetroArch: also download its cores bundle?")
    print("  RetroArch plays nothing without cores. It can fetch them later with its online")
    print("  updater, but the bundle saves every core for that exact RetroArch version - useful")
    print("  for an archive or offline use. It is large: one .7z per platform you download.")
    print("  Saved in RetroArch/<OS>/extras/RetroArch cores/ and never unpacked.")
    while True:
        text = _ask(f"  Download the cores bundle? {'[Y/n]' if current else '[y/N]'}: ").lower()
        if not text:
            return current
        if text in ("y", "yes", "n", "no"):
            return text.startswith("y")
        print("  Please answer y or n.")


def pick_cpu(current):
    """The CPU types question."""
    print("\n  (If an emulator has no build for these, the closest one available is downloaded.)")
    return pick_options("Which CPU types do you want builds for? (Windows / Linux / macOS)",
                        CPU_TYPES, CPU_HELP, current)


def pick_keep(current):
    """The question: how many archived versions to keep (0 = all)."""
    print("\nHow many old versions should each _archive folder keep?")
    print("  Older archived versions are deleted automatically. 'all' keeps everything.")
    shown = str(current) if current else "all"
    while True:
        text = _ask(f"  Keep [{shown}]: ").lower()
        if not text:
            return current
        if text in ("all", "0"):
            return 0
        if text.isdigit():
            return int(text)
        print("  Enter a number such as 3, or 'all'.")


def pick_unpack(current):
    """The question: unpack downloaded archives or not."""
    print("\nUnpack downloaded .zip / .7z / .tar files into a ready-to-run folder next to them?")
    print("  - .7z files need 7-Zip installed (or: pip install py7zr).")
    print("  - When a version is replaced, its unpacked folder is archived or deleted with it,")
    print("    so keep saves and settings outside it, or back them up.")
    while True:
        text = _ask(f"  Unpack? {'[Y/n]' if current else '[y/N]'}: ").lower()
        if not text:
            return current
        if text in ("y", "yes", "n", "no"):
            return text.startswith("y")
        print("  Please answer y or n.")


def pick_layout(current):
    """The question: OS folders, or all files together in each emulator's folder."""
    print("\nHow should downloads be organised inside each emulator's folder?\n")
    keys = list(LAYOUTS)
    for i, k in enumerate(keys, 1):
        print(f"  {'*' if k == current else ' '}{i}. {LAYOUTS[k]}")
    print("\n  Files you already have are moved to match. Enter keeps the * choice.")
    while True:
        text = _ask("  Choice: ").lower()
        if not text:
            return current
        if text in ("1", "2"):
            return keys[int(text) - 1]
        if text in ("os", "by os", "folders"):
            return "by_os"
        if text in ("flat", "together", "root"):
            return "flat"
        print("  Please enter 1 or 2.")


def ask_settings(sel, which):
    """Ask the extra-setting questions named in `which` and store the answers in sel."""
    if "layout" in which:
        sel["layout"] = pick_layout(sel["layout"])
    if "cpu" in which and {"Windows", "Linux", "macOS"} & set(sel["oses"]):
        sel["cpu"] = pick_cpu(sel["cpu"])
    if "keep_archived" in which:
        sel["keep_archived"] = pick_keep(sel["keep_archived"])
    if "unpack" in which:
        sel["unpack"] = pick_unpack(sel["unpack"])
    if "extras" in which:
        print("\n  (Saved in <Emulator>/<OS>/extras/<type>/, never unpacked. Files with no OS"
              " go in <Emulator>/Other/.)")
        sel["extras"] = pick_options("Which extra files do you want to keep as well?",
                                     EXTRA_TYPES, EXTRA_HELP, sel["extras"], allow_none=True)
    if "retroarch_cores" in which and "retroarch" in sel["emulators"]:
        sel["retroarch_cores"] = pick_retroarch_cores(sel.get("retroarch_cores", False))
    for kind, side in SIDE_LISTS.items():                # launchers, then tools
        if side["sel"] in which:
            sel[side["sel"]] = pick_side(kind, sel.get(side["sel"]) or {}, sel["oses"])


def run_picker(root, current):
    """The full set of questions (first run, or --select). Saves selection.json and then
    offers to keep / archive / delete emulators, launchers and tools you deselected.
    """
    cur = current or {"emulators": [], "oses": list(ALL_OSES), "linux_formats": list(LINUX_FORMATS),
                      "cpu": list(CPU_TYPES), "keep_archived": 0, "unpack": False, "extras": [],
                      "layout": "by_os", "launchers": {}, "tools": {}, "retroarch_cores": False}
    emus = pick_emulators(cur["emulators"])
    oses = pick_options("Which operating systems do you want downloads for?",
                        ALL_OSES, OS_HELP, cur["oses"])
    formats = cur["linux_formats"]
    if "Linux" in oses:
        formats = pick_options("Which Linux package types do you want?",
                               LINUX_FORMATS, FORMAT_HELP, cur["linux_formats"])
    sel = {"emulators": emus, "oses": oses, "linux_formats": formats, "cpu": cur["cpu"],
           "keep_archived": cur["keep_archived"], "unpack": cur["unpack"], "extras": cur["extras"],
           "layout": cur["layout"], "launchers": cur["launchers"], "tools": cur.get("tools") or {},
           "retroarch_cores": cur["retroarch_cores"],
           "ask_github_token": cur.get("ask_github_token", True)}
    ask_settings(sel, NEW_SETTINGS)
    save_selection(root, sel)
    print(f"\nSaved to {root / SELECTION_FILE}. Run with --select to change it.")
    handle_deselected(root, emus)
    for kind, side in SIDE_LISTS.items():
        handle_deselected(folder_of(root, kind), sel[side["sel"]], side["table"], side["what"])
    return sel


def ask_missing_settings(root, sel):
    """A selection saved by an older version of this script: ask only the new questions."""
    print("\nThis version of Emu Tracker has new settings. Your other choices are kept.")
    ask_settings(sel, sel["_missing"])
    sel["_missing"] = []
    save_selection(root, sel)
    print(f"Saved to {root / SELECTION_FILE}.")


# --------------------------------------------------------------------------
# Reference files in the root folder: emulators.txt and README.txt
# --------------------------------------------------------------------------
SYSTEMS_FILE = "emulators.txt"
OLD_SYSTEMS_FILE = "Emulators.txt"      # its name in earlier versions
README_FILE = "README.txt"
OLD_COMMANDS_FILE = "Commands.txt"      # what README.txt was called in older versions


def local_info(root, cfg):
    """(version text, OSes text) for what is on disk, from the emulator's manifest."""
    manifest = load_manifest(root / cfg["name"])
    versions, oses = [], set()
    for channel in ("stable", "nightly"):
        if channel not in manifest:
            continue
        files = channel_state(manifest, channel)["files"]
        if not files:
            continue
        oses |= {record_os(rp, r) for rp, r in files.items()}
        v = ", ".join(sorted({r.get("version") or "?" for r in files.values()}))
        versions.append(v + (f" ({cfg.get('nightly_label', 'nightly')})" if channel == "nightly" else ""))
    return "; ".join(versions), ", ".join(o for o in ALL_OSES if o in oses)


def _table_row(cells, widths, wrap_last):
    """One table row; the last column wraps onto extra lines."""
    head = "".join(f"{c:<{w}}" for c, w in zip(cells[:-1], widths))
    lines = textwrap.wrap(cells[-1], wrap_last) or [""]
    return [head + lines[0]] + [" " * len(head) + l for l in lines[1:]]


def _clip(text, width):
    """Shorten text to fit a column, ending in '...'."""
    return text if len(text) < width - 1 else text[:width - 4] + "..."


def write_systems_file(root, selected, sel):
    """<root>/emulators.txt - your emulators (version, OSes on disk, systems), the ones
    you could add, and which emulators cover each system."""
    width = 120
    mine = sorted(selected, key=lambda k: EMULATORS[k]["name"].lower())
    others = sorted((k for k in EMULATORS if k not in selected), key=lambda k: EMULATORS[k]["name"].lower())
    lines = ["Emulators, launchers and tools tracked by emutracker.py",
             f"Updated {datetime.now():%Y-%m-%d %H:%M}"]
    if sel:
        lines.append(f"Downloading for: {', '.join(sel['oses'])}"
                     + (f"   (Linux: {', '.join(sel['linux_formats'])})" if "Linux" in sel["oses"] else ""))
        lines.append(f"CPU types: {', '.join(sel['cpu'])}   |   "
                     f"Archive keeps: {sel['keep_archived'] or 'all'} old version(s)   |   "
                     f"Unpack downloads: {'yes' if sel['unpack'] else 'no'}")
        lines.append("Extra files: " + (", ".join(EXTRA_DIRS[e] for e in sel["extras"]) or "none")
                     + "   |   Folders: " + ("one per OS" if sel["layout"] == "by_os" else
                                             "all files together in each emulator's folder"))
        if "retroarch" in selected:
            lines.append(f"RetroArch cores bundle: {'yes' if sel['retroarch_cores'] else 'no'}")
    else:
        lines.append("No saved selection - every emulator is checked. Run with --select to choose.")

    bad = failing_sources(root)
    if bad:
        lines += ["", "", f"!! SOURCES THAT KEEP FAILING ({len(bad)}) - failed {FAIL_ALERT}+ runs in a row;"
                  " the download may have moved", ""]
        for nm, st in bad:
            lines += _table_row([nm, f"{st['fails']} runs since {st.get('since', '?')[:10]}",
                                 st.get("error", "?")], [20, 26], width - 46)

    w = [20, 26, 24]
    lines += ["", "", f"YOUR EMULATORS ({len(mine)})", ""]
    lines += _table_row(["Emulator", "Version", "Downloaded for", "Systems"], w, width - sum(w))
    lines += _table_row(["--------", "-------", "--------------", "-------"], w, width - sum(w))
    for k in mine:
        cfg = EMULATORS[k]
        version, oses = local_info(root, cfg)
        systems = ", ".join(cfg.get("systems") or ["?"]) + (f"  [{cfg['note']}]" if cfg.get("note") else "")
        lines += _table_row([cfg["name"], _clip(version or "not downloaded yet", w[1]),
                             _clip(oses or "-", w[2]), systems], w, width - sum(w))

    if others:
        lines += ["", "", f"ALSO AVAILABLE ({len(others)}) - run with --select to add", ""]
        lines += _table_row(["Emulator", "Systems"], w[:1], width - w[0])
        lines += _table_row(["--------", "-------"], w[:1], width - w[0])
        for k in others:
            cfg = EMULATORS[k]
            systems = ", ".join(cfg.get("systems") or ["?"]) + (f"  [{cfg['note']}]" if cfg.get("note") else "")
            lines += _table_row([cfg["name"], systems], w[:1], width - w[0])

    for kind, side in SIDE_LISTS.items():         # launchers, then tools
        lines += _side_tables(root, kind, side, (sel or {}).get(side["sel"]) or {}, width)

    by_system = {}
    for k in sorted(EMULATORS, key=lambda k: EMULATORS[k]["name"].lower()):
        for s in EMULATORS[k].get("systems") or []:
            by_system.setdefault(s, []).append(EMULATORS[k]["name"] + ("*" if k in selected else ""))
    col = max(len(s) for s in by_system) + 3
    lines += ["", "", "BY SYSTEM  (* = one of your emulators)", ""]
    lines += _table_row(["System", "Emulators"], [col], width - col)
    lines += _table_row(["------", "---------"], [col], width - col)
    for s in sorted(by_system):
        lines += _table_row([s, ", ".join(by_system[s])], [col], width - col)

    root.mkdir(parents=True, exist_ok=True)
    # Older versions wrote "Emulators.txt". Remove it first: on Windows and macOS file
    # names ignore case, so writing "emulators.txt" would keep the old capital E.
    if OLD_SYSTEMS_FILE in os.listdir(root):
        (root / OLD_SYSTEMS_FILE).unlink()
    (root / SYSTEMS_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _side_tables(root, kind, side, chosen, width):
    """emulators.txt lines for the launchers or tools: the ones you chose (version on
    disk, OSes, which releases you follow), then the ones you could add."""
    table, title = side["table"], side["what"].upper()         # e.g. ROM TOOLS
    column = side["one"][0].upper() + side["one"][1:]         # e.g. tool
    by_name = sorted(table, key=lambda k: table[k]["name"].lower())
    base = folder_of(root, kind)
    lw = [20, 26, 24]
    lines = ["", "", f"YOUR {title} ({len(chosen)})  - in {side['dir']}/", ""]
    if chosen:
        lines += _table_row([column, "Version", "Downloaded for", "About"], lw, width - sum(lw))
        lines += _table_row(["-" * len(column), "-------", "--------------", "-----"], lw, width - sum(lw))
        for k in (k for k in by_name if k in chosen):
            cfg = table[k]
            version, oses = local_info(base, cfg)
            if not version:
                version = "manual download" if cfg.get("manual") else "not downloaded yet"
            about = f"{cfg['about']}  [{cfg['platforms']}; versions: {chosen[k]}]"
            lines += _table_row([cfg["name"], _clip(version, lw[1]), _clip(oses or "-", lw[2]), about],
                                lw, width - sum(lw))
    else:
        lines.append("None selected - run with --select to add some.")
    others = [k for k in by_name if k not in chosen]
    if others:
        lines += ["", "", f"{title} ALSO AVAILABLE ({len(others)}) - run with --select to add", ""]
        lines += _table_row([column, "Runs on", "About"], [20, 26], width - 46)
        lines += _table_row(["-" * len(column), "-------", "-----"], [20, 26], width - 46)
        for k in others:
            cfg = table[k]
            lines += _table_row([cfg["name"], cfg["platforms"], cfg["about"]
                                 + ("  (manual download)" if cfg.get("manual") else "")], [20, 26], width - 46)
    return lines


def readme_text():
    """The text of README.txt: what the script does and every command and option."""
    keys = sorted(EMULATORS, key=lambda k: EMULATORS[k]["name"].lower())
    key_lines = [f"    {k:<18} {EMULATORS[k]['name']}" for k in keys]

    def side_lines(table):
        """'key  Name  runs on' for each launcher / tool, for the --only lists."""
        return "\n".join(f"    {k:<18} {table[k]['name']:<17} {table[k]['platforms']}"
                         + ("  (manual download)" if table[k].get("manual") else "")
                         for k in sorted(table, key=lambda k: table[k]["name"].lower()))
    return f"""emutracker.py - read me
========================

emutracker.py downloads emulators (and launchers / frontends, and tools) from
their official release pages and keeps them up to date. When a new version comes out, the version
it replaces is moved to an _archive folder (or deleted, if you prefer), so you build
up an archive of every version you have downloaded.

This file lists every command and option. It is rewritten each time the script runs.


HOW TO RUN IT
-------------
Run these from the folder that contains emutracker.py. On Windows use "py" or
"python" instead of "python3" if that is how Python is installed.

The first time you run the script it asks which emulators, operating systems and
Linux package types you want, and saves your answers in {EMULATORS_DIR}/{SELECTION_FILE}.
Later runs use that selection without asking.


EVERYDAY USE
------------
  python3 emutracker.py
      Check every selected emulator and download anything new.

  python3 emutracker.py --check
      Dry run: show what is new without downloading anything.

  python3 emutracker.py --list
      Show which versions you have on disk, and any download source that has
      been failing.

  python3 emutracker.py --verify
      Check every downloaded and archived file against the SHA-256 checksum
      recorded when it was downloaded. Reports files that are MISSING or whose
      contents CHANGED (disk errors, accidental edits). Files that have no
      checksum yet get one recorded, so they are checked from then on.
      Downloads nothing. Worth running every few months on an archive.

  python3 emutracker.py --usage
      Show how much space each emulator uses: current files and old versions.

  python3 emutracker.py --trim --keep 3
      Remove all but the last 3 old versions from every _archive folder now
      (the limit otherwise applies only when another version is archived).
      Add --check to see how much it would free first.

  python3 emutracker.py --this-pc
      Download only the one build of each emulator that fits this computer
      (its OS, CPU and, on Linux, your distribution's package type).

  python3 emutracker.py --explain --only pcsx2
      Show how each file of PCSX2's latest release is sorted (OS, Linux package
      type, CPU type, extras) and whether a run would download it - and if not,
      why. Marks the one file that fits this computer best. Downloads nothing.
      Useful when a file is missed or lands in the wrong folder.

  python3 emutracker.py --add-github "My Emulator" owner/repo
  python3 emutracker.py --add-link "My Emulator" <download link> [<link> ...]
      Add your own emulator (saved in custom_emulators.json; the app shows it
      too). Then download it with --only custom_my_emulator (--list-keys shows
      every name). Add --add-as launcher or --add-as tool to add a launcher or
      tool instead (custom_launchers.json / custom_tools.json).

  python3 emutracker.py --select
      Change your saved choices: emulators, OSes, Linux package types, CPU types,
      folder layout (one folder per OS, or all files together), how many archived
      versions to keep, whether to unpack downloads, and which extra files to keep
      (libretro cores, servers, source code, debug symbols...), whether to
      download RetroArch's cores bundle (asked when RetroArch is selected), and which
      launchers / frontends and tools to keep (and whether stable,
      pre-release or both).
      Changing the folder layout moves the files you already have.
      Emulators, launchers or tools you deselect: you are asked to keep, archive
      or delete their folders.


ONE-OFF CHOICES (do not change your saved selection)
-----------------------------------------------------
  --only <name> [<name> ...]
      Only these emulators / launchers / tools this run,
      e.g.  --only pcsx2 dolphin es_de igir
      (names are listed at the bottom of this file).

  --os <os> [<os> ...]
      Only these operating systems this run: windows linux macos android ios
      e.g.  --os windows linux

  --linux-formats <type> [<type> ...]
      Only these Linux package types this run: appimage deb rpm flatpak archive
      ("archive" = tar / zip archives and plain programs)
      e.g.  --os linux --linux-formats appimage

  --nightly
      Use development / nightly builds where the emulator has them.
      They go in <Emulator>/<OS>/nightly/ and are tracked separately from stable.
      Launchers and tools are not affected: they use the versions chosen in
      --select.

  --launcher-versions stable|prerelease|both
  --tool-versions stable|prerelease|both
      Which launcher (or tool) versions to check this run, for every one.
      Pre-releases go in {LAUNCHERS_DIR}/<Launcher>/<OS>/pre-release/
      ({TOOLS_DIR}/<Tool>/<OS>/pre-release/).

  --no-launchers
  --no-tools
      Skip the launchers (or the tools) this run.

  --offline
      Don't check online for an updated emulator list or a new Emu Tracker
      (otherwise checked once a day).

  --cpu <type> [<type> ...]
      Only these CPU types this run: x64 arm64 x86 arm32
      e.g.  --cpu x64      (Android / iOS files are never filtered by CPU)

  --keep <N>
      Keep only the last N versions in each _archive folder this run (0 = all).

  --unpack / --no-unpack
      Unpack (or don't unpack) .zip / .7z / .tar downloads this run.

  --extras <type> [<type> ...]
      Extra files to download as well this run:
      libretro server aab source debug checksums unsorted  (or: all / none)
      e.g.  --extras all

  --retroarch-cores / --no-retroarch-cores
      Download (or don't download) RetroArch's all-cores bundle this run.

  --force
      Download again even if you already have the latest version.

  --jobs <N>
      How many files to download at the same time (default 3; 1 = one at a time).

  --no-progress
      Plain text lines instead of live progress bars. (Bars switch off by
      themselves when the output goes to a file or a scheduled task.)
      The bars are blue, and the Overall bar green; to keep the bars but drop
      the colors, set the NO_COLOR environment variable.


DOWNLOADS: SAFETY CHECKS
------------------------
  - Every file is checked when it arrives: not a web page, the full size,
    the host's checksum when it gives one, and archives open correctly.
  - Its SHA-256 is recorded (in manifest.json, and in _archive/checksums.sha256
    once it is archived) - see --verify. Each emulator folder also has a
    checksums.sha256 for its current files, so a copy can be checked anywhere
    without this tool:  cd <emulator folder> && sha256sum -c checksums.sha256
  - Interrupted downloads resume: a dropped connection carries on from where it
    stopped. If it still can't finish, the partial file (<name>.part) is kept
    and the next run continues it - as long as the host still offers that same
    file; otherwise it starts again.
  - Before downloading, the script checks there is room on the drive (plus
    500 MB spare; unpacking counts double). If not, that emulator is skipped.
  - A download source that fails {FAIL_ALERT} runs in a row is flagged at the end
    of the run, in emulators.txt and in --list: the project may have moved its
    downloads or changed its website.


OLD VERSIONS
------------
When an update arrives, the files it replaces are handled like this:
  (default)                 ask each time: archive or delete
  --old-versions archive    always move them to <Emulator>/<OS>/_archive/
  --old-versions delete     always delete them
  --prune                   same as --old-versions delete
When nobody is at the keyboard (scheduled task), old versions are archived.
Only the OS folders an update actually downloads into are touched.
If you chose a limit (see --select or --keep), only the newest N archived versions
are kept in each _archive folder; older ones are deleted.
Unpacked folders are archived or deleted together with their download, so keep
saves and settings outside them, or back them up.


RUNNING ON A SCHEDULE
---------------------
  python3 emutracker.py --watch 6
      Keep running and check every 6 hours (Ctrl+C to stop).

  python3 emutracker.py --old-versions archive
      Good for Task Scheduler / cron: never stops to ask a question.


OTHER OPTIONS
-------------
  --dir <folder>
      Use a different download folder. It holds {EMULATORS_DIR}/, {LAUNCHERS_DIR}/ and
      {TOOLS_DIR}/. Without it, the folder chosen in the app (Settings > Download
      location) is used, or the current folder if none is set.

  --emulators-dir <folder>
  --launchers-dir <folder>
  --tools-dir <folder>
      Keep the emulators (or launchers, or tools) in a folder of their own,
      e.g. on another drive, instead of in {EMULATORS_DIR}/, {LAUNCHERS_DIR}/ or
      {TOOLS_DIR}/ in the download folder. Without these, the folders chosen in
      the app (Settings > Download location) are used when the app's download
      folder is. Files already in the old place are not moved.

  GitHub token
      Without one, GitHub allows 60 checks an hour - not enough for a full run.
      With one it allows 5,000. To make one: github.com > Settings > Developer
      settings > Personal access tokens > Fine-grained tokens > Generate new token.
      Repository access: "Public repositories (read-only)"; no permissions needed.

      Paste the token into {token_file()}
      on its own line (the script creates the file with these instructions; lines
      starting with # are ignored). The app's Settings > GitHub API token uses the
      same file. It is never kept in the download folder, which may be shared. While there is no token, the script waits at the start of each run
      for you to paste one, then checks it with GitHub before downloading anything.
      This is the first question the script asks. Answer s to skip that run, or n
      to stop being asked (saved in {SELECTION_FILE}).
      Scheduled runs never wait. Each run says whether a token was found (never
      the token itself).
      Keep that file private. If the token is ever shared, revoke it on
      GitHub and make a new one.


EXAMPLES
--------
  python3 emutracker.py --only rpcs3 --os windows --check
  python3 emutracker.py --os linux --linux-formats appimage flatpak
  python3 emutracker.py --nightly --only eden ryubing
  python3 emutracker.py --watch 12 --old-versions delete


FOLDERS
-------
The download folder you chose holds three folders, laid out the same way inside:
  {EMULATORS_DIR + "/":<16} the emulators, and the files listed below
  {LAUNCHERS_DIR + "/":<16} launchers / frontends, one folder per launcher
                   ({LAUNCHERS_DIR}/_archive/ = launchers you deselected and archived)
  {TOOLS_DIR + "/":<16} tools, one folder per tool
                   ({TOOLS_DIR}/_archive/ = tools you deselected and archived)


FILES IN THIS FOLDER ({EMULATORS_DIR}/)
--------------------------------------
  {SYSTEMS_FILE:<16} your emulators, launchers and tools, their versions, and
                   which systems each emulator covers
  {README_FILE:<16} this file
  {SELECTION_FILE:<16} your saved selection (change it with --select)
  {LOG_FILE:<16} what each run downloaded, archived, deleted or failed on
                   (older logs: {LOG_FILE}.1, .2, .3)
  {STATUS_FILE:<16} when each download source last worked, and how many runs
                   in a row it has failed
  _archive/        emulator folders you archived when deselecting them
  <Emulator>/      downloads, one folder per emulator. Inside it, depending on
                   the folder layout you chose:
                     one per OS:     <OS>/<file>, <OS>/extras/<type>/<file>,
                                     Other/extras/<type>/<file> (no specific OS)
                     all together:   <file>, extras/<type>/<file>
                   _archive/ holds older versions, next to the files they replaced,
                   with checksums.sha256 listing each one's checksum.


EMULATOR NAMES FOR --only
-------------------------
""" + "\n".join(key_lines) + """


LAUNCHER NAMES FOR --only
-------------------------
""" + side_lines(LAUNCHERS) + """


ROM TOOL NAMES FOR --only
-------------------------
""" + side_lines(TOOLS) + "\n"


# --------------------------------------------------------------------------
# Folder layout: finding the emulators folder in the folder you chose, and moving the
# launchers out of it for setups made by versions before 1.3.0 (see "Folder layout" at
# the top for how the folders fit together).
# --------------------------------------------------------------------------
def is_emulators_folder(folder):
    """True if `folder` is itself an emulators folder: it holds this script's own files.
    Versions before 1.3.0 had you choose the emulators folder itself, so a folder chosen
    then (or chosen by mistake now) is recognised and used as it is. A folder that holds
    an emulators/ folder is a main folder, whatever else is in it. Names are matched
    exactly (_exact_names), so a main folder's launchers/ is never taken for Launchers/."""
    folder = Path(folder)
    if _exact_names(folder, [EMULATORS_DIR]):  # it holds an emulators folder: it's a main folder
        return False
    return bool(_exact_names(folder, [SELECTION_FILE, STATUS_FILE, SYSTEMS_FILE, OLD_SYSTEMS_FILE,
                                      LOG_FILE, *OLD_LAUNCHERS_DIRS]))


def emulators_folder(chosen):
    """The emulators folder for the download folder you chose: <chosen>/emulators, unless
    `chosen` is already an emulators folder (see is_emulators_folder)."""
    chosen = Path(chosen)
    return chosen if is_emulators_folder(chosen) else chosen / EMULATORS_DIR


def upgrade_layout(root):
    """Versions before 1.3.0 kept the launchers inside the emulators folder (_Launchers/,
    and before that Launchers/). Move them beside it, to launchers/ - everything inside
    stays as it is, and the move is a rename, so it takes no time. Does nothing once
    done. If the move isn't possible, the launchers stay where they are and are still
    used there (folder_of() finds them). Also renames rom-tools/ to tools/ (1.6.0).
    Returns a message for the app, or ""."""
    root = Path(root)
    new = _side_folder(root, "launcher")
    try:
        names = os.listdir(root)       # exact names: on Windows / macOS, case doesn't count
    except OSError:
        return ""
    for name in OLD_LAUNCHERS_DIRS:
        old = root / name
        if name not in names or not old.is_dir():
            continue
        if new.exists():
            msg = (f"Both {old} and {new} exist. The launchers in {new} are used - move "
                   f"anything you want to keep from {old} into it, then delete {old}.")
        else:
            try:
                old.rename(new)
            except OSError as e:
                msg = (f"Couldn't move {old} to {new} ({e}), so the launchers stay where "
                       f"they are. Move the folder yourself to finish.")
            else:
                LOG.info(f"moved {old} -> {new}")
                msg = f"Moved the launchers out of the emulators folder: {old} -> {new}"
        print(f"({msg})")
        break
    else:
        msg = ""
    return "\n\n".join(m for m in (msg, _rename_tools_folder(root)) if m)


def _rename_tools_folder(root):
    """Versions before 1.6.0 called the tools folder rom-tools/. Rename it to tools/, once
    (a rename: nothing inside changes, and it takes no time). If it can't be renamed, the
    tools stay in rom-tools/ and are still used there (folder_of() finds them). Returns a
    message for the app, or ""."""
    if FOLDERS.get("tool"):                             # the tools have a folder of their own
        return ""
    new = _side_folder(root, "tool")
    old = new.parent / OLD_TOOLS_DIR
    if not _exact_names(new.parent, [OLD_TOOLS_DIR]) or not old.is_dir():
        return ""
    if _exact_names(new.parent, [TOOLS_DIR]):
        msg = (f"Both {old} and {new} exist. The tools in {new} are used - move anything you "
               f"want to keep from {old} into it, then delete {old}.")
    else:
        try:
            old.rename(new)
        except OSError as e:
            msg = (f"Couldn't rename {old} to {new} ({e}), so the tools stay where they are. "
                   f"Rename the folder yourself to finish.")
        else:
            LOG.info(f"moved {old} -> {new}")
            msg = f"Renamed the tools folder: {old} -> {new}"
    print(f"({msg})")
    return msg


def write_reference_files(root, selected, sel):
    """Write emulators.txt and README.txt in the root folder (README only when it changed),
    and remove the Commands.txt that older versions wrote.
    """
    root.mkdir(parents=True, exist_ok=True)
    write_systems_file(root, selected, sel)
    p, text = root / README_FILE, readme_text()
    if not p.exists() or p.read_text(encoding="utf-8") != text:
        p.write_text(text, encoding="utf-8")
    old = root / OLD_COMMANDS_FILE           # replaced by README.txt: remove the script's old copy
    if old.exists() and old.read_text(encoding="utf-8", errors="replace").startswith("emu_tracker.py - command"):
        old.unlink()


# --------------------------------------------------------------------------
# One copy at a time
# The app and the command line can both update the same collection - a scheduled run while
# the app is downloading, say. Two of them writing the same manifest or _archive folder at
# once could lose files, so whoever starts work holds a lock on LOCK_FILE in the emulators
# folder, and the other is told to try later. The operating system lets go of the lock when
# the program ends, even after a crash or power cut, so a leftover file never blocks anything.
# --------------------------------------------------------------------------
LOCK_FILE = ".emutracker.lock"


class FolderBusy(RuntimeError):
    """Another copy of Emu Tracker is working on this collection."""
    def __init__(self):
        super().__init__("another copy of Emu Tracker (the app or the command line) is updating "
                         "this collection - try again when it has finished")


def _try_lock(f):
    """Lock open file `f` for this program. False if another program holds it. True also when
    the drive can't lock files at all (some network shares): then we carry on without."""
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK):
            return False                       # (EDEADLK is how Windows says "someone has it")
        LOG.warning(f"can't lock {LOCK_FILE} ({e}) - carrying on without")
        return True


class CollectionLock:
    """The lock described above, shared by everything in this program. The app runs several
    jobs at once: the first one to start takes the lock, the last one to finish gives it back,
    so an open but idle window never holds up a scheduled run.
        with COLLECTION_LOCK.hold(root): ...     # raises FolderBusy if another copy has it"""
    def __init__(self):
        self._guard = threading.Lock()
        self._users = 0
        self._file = None

    @contextlib.contextmanager
    def hold(self, root):
        with self._guard:
            if not self._users:
                root = Path(root)
                root.mkdir(parents=True, exist_ok=True)
                f = open(root / LOCK_FILE, "a+")
                if not _try_lock(f):
                    f.close()
                    raise FolderBusy()
                self._file = f
            self._users += 1
        try:
            yield
        finally:
            with self._guard:
                self._users -= 1
                if not self._users:
                    self._file.close()          # closing the file lets go of the lock
                    self._file = None


COLLECTION_LOCK = CollectionLock()


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
def add_custom_from_cli(ap, args, root):
    """--add-github NAME OWNER/REPO, --add-link NAME URL [URL...]; --add-as launcher / tool
    adds a launcher or tool instead of an emulator."""
    if args.add_github:
        name, text = args.add_github
        repo = github_repo(text)
        if not repo:
            ap.error(f"--add-github: give the repository as owner/repo or its GitHub link, not {text!r}")
        cfg = {"name": name.strip(), "source": "github", "repo": repo}
    else:
        if len(args.add_link) < 2:
            ap.error("--add-link: give a name, then one or more download links")
        name, urls = args.add_link[0].strip(), []
        for url in args.add_link[1:]:
            if not re.match(r"https?://", url):
                ap.error(f"--add-link: not a web link: {url}")
            os_name = detect_os(urllib.parse.unquote(url.split("?")[0].rsplit("/", 1)[-1]))
            if not os_name:
                ap.error(f"--add-link: can't tell which OS this file is for: {url}\n"
                         f"(add it in the app instead, where you can choose the OS)")
            urls.append({"url": url, "os": os_name})
        cfg = {"name": name, "source": "static", "urls": urls}
    kind = args.add_as
    if not cfg["name"]:
        ap.error(f"give the {CUSTOM_WHAT[kind]} a name")
    try:
        key = add_custom_emulator(root, cfg, kind)
    except ValueError as e:
        ap.error(str(e))
    print(f"Added {cfg['name']} (key: {key}) to {root / CUSTOM_FILES[kind]}.\n"
          f"Download it with:  --only {key}   (or pick it with --select)")


def _best_names(rel):
    """--this-pc: the one file of a release that fits this computer best (or none)."""
    best = best_for_this_pc(rel)
    return {best.name} if best else set()


def explain(cfg, nightly, oses, formats):
    """--explain: how each file of the latest release was sorted (OS, Linux package type, CPU,
    extras), whether a run with your settings would download it and if not why, and which one
    file fits this computer best. Downloads and changes nothing - for when a file lands in the
    wrong place or is missed, e.g. after a project renames its downloads."""
    global DROPPED
    label = cfg.get("nightly_label", "nightly") if nightly else "stable"
    print(f"\n== {cfg['name']} ({label}) ==")
    if cfg.get("retired") or cfg.get("manual"):
        print(f"  Nothing to sort: {cfg.get('retired') or cfg.get('manual')}")
        return
    DROPPED = []
    try:
        rel = fetch_release(cfg, nightly)
    finally:
        dropped, DROPPED = DROPPED, None
    if rel is None:
        print("  This source has nothing configured for that channel.")
        return
    print(f"  Latest: {rel.version}")
    why, fallbacks, _ = choose_files(rel.assets, oses, formats)
    best = best_for_this_pc(rel)
    for a in rel.assets:
        os_note = a.os
        if a.os != "Other" and detect_os(a.name) is None:
            os_note += " (the name doesn't say; this entry's default)"
        facts = [os_note]
        if a.os == "Linux":
            facts.append(f"type {linux_format(a.name)}")
        cpu = detect_cpu(a.name)
        facts.append(f"CPU {cpu}" if cpu else "CPU not in the name")
        if a.extra:
            facts.append(f"extra: {EXTRA_DIRS.get(a.extra, a.extra)}")
        verdict = "would download" if not why[id(a)] else f"skipped: {why[id(a)]}"
        print(f"  {a.name}\n      {', '.join(facts)} -> {verdict}"
              + ("  [best for this PC]" if a is best else ""))
    for os_name, names in fallbacks:
        print(f"  (no {'/'.join(SETTINGS['cpu'])} build for {os_name}, so all {len(names)} taken)")
    for name, reason in dropped:
        print(f"  {name}\n      dropped: {reason}")
    if best is None:
        print(f"  No file here runs on this computer ({HOST_OS} {HOST_CPU}).")


def run_jobs(args, root, keys, sides):
    """What a run checks, in order: (cfg, folder it goes in, nightly) for each emulator, then
    each launcher, then each tool, with each group's title (a str) before it.
    keys: emulators to check. sides: the launchers and tools to check,
    {"launcher": {key: "stable"|"prerelease"|"both"}, "tool": {...}}."""
    if getattr(args, "both_channels", False):     # data hoard: stable + nightly where there is one
        jobs = [(EMULATORS[k], root, n) for k in keys
                for n in ([False, True] if EMULATORS[k].get("source") in NIGHTLY_SOURCES else [False])]
    else:
        jobs = [(EMULATORS[k], root, args.nightly) for k in keys]
    for kind, side in SIDE_LISTS.items():         # then the launchers, then the tools
        chosen = sides.get(kind) or {}
        if chosen:
            jobs.append(side["title"])            # a heading between the groups
        for k, versions in chosen.items():
            cfg = side["table"][k]
            if cfg.get("manual") or cfg.get("source") not in NIGHTLY_SOURCES:
                versions = "stable"               # manual download, or a site with no pre-releases
            if versions in ("stable", "both"):
                jobs.append((cfg, folder_of(root, kind), False))
            if versions in ("prerelease", "both"):
                jobs.append((cfg, folder_of(root, kind), True))
    return jobs


def run_once(args, root, keys, oses, formats, sides):
    """Check and update everything in run_jobs() (the arguments are the same; see there)."""
    if not args.check:
        LOG.info(f"run started: {len(keys)} emulator(s), "
                 + "".join(f"{len(sides.get(kind) or {})} {side['one']}(s), " for kind, side in SIDE_LISTS.items())
                 + ", ".join(oses) + (" (nightly)" if args.nightly else ""))
    jobs = run_jobs(args, root, keys, sides)
    counts = {}
    for job in jobs:
        if isinstance(job, str):
            print(f"\n---- {job} ----")
            continue
        cfg, base, nightly = job
        error = ""
        try:
            if getattr(args, "this_pc", False):
                status = process(cfg, base, ALL_OSES, LINUX_FORMATS, nightly, args.force, args.check,
                                 pick=_best_names)
            else:
                status = process(cfg, base, oses, formats, nightly, args.force, args.check)
        except Exception as e:
            print(f"  !! {cfg['name']} failed: {e}")
            if not args.check:
                LOG.error(f"{cfg['name']}: {e}")
            status, error = "failed", str(e)
        record_status(root, cfg, nightly, status, error)
        counts[status] = counts.get(status, 0) + 1
    summary = ", ".join(f"{n} {s}" for s, n in sorted(counts.items()))
    print(f"\nSummary: {summary}")
    report_failing(root, [(j[0], j[2]) for j in jobs if not isinstance(j, str)])
    if not args.check:
        LOG.info(f"run finished: {summary}")


def main():
    """Read the command line, ask any questions that are due (GitHub token first, then
    the picker or new settings), apply the settings for this run, then check every
    selected emulator, launcher and tool - once, or every N hours with --watch.
    """
    load_cached_definitions()
    ap = argparse.ArgumentParser(description="Download and update emulators, launchers and tools.")
    ap.add_argument("--dir", help=f"download folder, holding {EMULATORS_DIR}/, {LAUNCHERS_DIR}/ and "
                                  f"{TOOLS_DIR}/ (default: the one set in the app, else the current folder)")
    ap.add_argument("--select", action="store_true",
                    help="change your saved choices (emulators, OSes, Linux formats, CPU types, "
                         "archive limit, unpacking, extras, launchers, tools)")
    ap.add_argument("--only", nargs="+", metavar="KEY",
                    help="this run only: limit to these emulators / launchers / tools (keys as "
                         "--list-keys shows, e.g. dolphin pcsx2 igir)")
    ap.add_argument("--list-keys", action="store_true",
                    help="show every emulator / launcher / tool key (for --only) and exit")
    ap.add_argument("--launcher-versions", choices=list(SIDE_VERSIONS),
                    help="this run only: launcher versions to check (stable, prerelease or both)")
    ap.add_argument("--tool-versions", choices=list(SIDE_VERSIONS),
                    help="this run only: tool versions to check (stable, prerelease or both)")
    ap.add_argument("--emulators-dir", metavar="DIR",
                    help=f"keep the emulators in DIR instead of in the download folder's {EMULATORS_DIR}/")
    ap.add_argument("--launchers-dir", metavar="DIR",
                    help=f"keep the launchers in DIR instead of in the download folder's {LAUNCHERS_DIR}/")
    ap.add_argument("--tools-dir", metavar="DIR",
                    help=f"keep the tools in DIR instead of in the download folder's {TOOLS_DIR}/")
    ap.add_argument("--no-launchers", action="store_true", help="this run only: skip the launchers")
    ap.add_argument("--no-tools", action="store_true", help="this run only: skip the tools")
    ap.add_argument("--os", nargs="+", choices=[o.lower() for o in ALL_OSES],
                    help="this run only: limit to these operating systems")
    ap.add_argument("--linux-formats", nargs="+", choices=LINUX_FORMATS,
                    help="this run only: Linux package types to download")
    ap.add_argument("--cpu", nargs="+", choices=CPU_TYPES,
                    help="this run only: CPU types to download (Windows / Linux / macOS)")
    ap.add_argument("--keep", type=int, metavar="N",
                    help="this run only: keep the last N versions in each _archive folder (0 = all)")
    ap.add_argument("--unpack", action=argparse.BooleanOptionalAction, default=None,
                    help="this run only: unpack (or don't unpack) .zip/.7z/.tar downloads")
    ap.add_argument("--extras", nargs="+", choices=EXTRA_TYPES + ["all", "none"],
                    help="this run only: extra file types to download as well")
    ap.add_argument("--retroarch-cores", action=argparse.BooleanOptionalAction, default=None,
                    help="this run only: download (or don't) RetroArch's cores bundle")
    ap.add_argument("--jobs", type=int, default=3, metavar="N",
                    help="files to download at the same time (default 3)")
    ap.add_argument("--no-progress", action="store_true",
                    help="plain text output instead of live progress bars")
    ap.add_argument("--nightly", action="store_true", help="use dev/nightly builds where available")
    ap.add_argument("--check", action="store_true", help="dry run - report only, download nothing")
    ap.add_argument("--force", action="store_true", help="re-download even if up to date")
    ap.add_argument("--old-versions", choices=["ask", "archive", "delete"], default="ask",
                    help="what to do with older versions when an update arrives "
                         "(default: ask; non-interactive runs archive)")
    ap.add_argument("--prune", action="store_true", help="shortcut for --old-versions delete")
    ap.add_argument("--explain", action="store_true",
                    help="show how each file of the latest release is sorted and whether it would be "
                         "downloaded, and why; downloads nothing")
    ap.add_argument("--this-pc", action="store_true",
                    help="download only the one build of each emulator that fits this computer best "
                         "(as 'Get for this PC' in the app)")
    ap.add_argument("--offline", action="store_true",
                    help="don't check online for an updated emulator list or a new Emu Tracker")
    ap.add_argument("--add-github", nargs=2, metavar=("NAME", "OWNER/REPO"),
                    help="add your own emulator from a GitHub repository (saved; the app shows it too), then exit")
    ap.add_argument("--add-link", nargs="+", metavar=("NAME", "URL"),
                    help="add your own emulator from direct download links (NAME URL [URL...]), then exit")
    ap.add_argument("--add-as", choices=list(CUSTOM_FILES), default="emulator",
                    help="with --add-github / --add-link: add a launcher or tool instead of an emulator")
    ap.add_argument("--list", action="store_true", help="show locally installed versions and exit")
    ap.add_argument("--usage", action="store_true",
                    help="show the space each emulator uses (current files / old versions) and exit")
    ap.add_argument("--trim", action="store_true",
                    help="apply the 'keep N old versions' limit (--keep or your saved setting) to every "
                         "_archive folder now, then exit; with --check, only say what it would free")
    ap.add_argument("--verify", action="store_true",
                    help="check every downloaded and archived file against its recorded checksum, then exit")
    ap.add_argument("--watch", type=float, metavar="HOURS", help="keep running, re-check every N hours")
    hoard = ap.add_mutually_exclusive_group()
    hoard.add_argument("--hoard-lite", action="store_true",
                       help="data hoard: every emulator, launcher and tool, stable AND nightly builds, every CPU "
                            "type and Linux package type (for your selected OSes, or --os); no extras")
    hoard.add_argument("--hoard", action="store_true",
                       help="like --hoard-lite, plus all extra files (source code, debug symbols, "
                            "checksums, libretro cores, servers...)")
    args = ap.parse_args()
    upgrade_app_dirs()                       # settings folders from before 1.7.0 (once)

    if (missing := data_folder_missing()):          # the app's data is on a drive that isn't there
        ap.error(f"the app's data folder {missing} isn't there (is the drive connected?). Connect it, "
                 f"or in the app choose Settings > App data > This computer.")
    POLICY["mode"] = "delete" if args.prune else args.old_versions
    # The download folder you chose holds emulators/, launchers/ and tools/.
    # `root` is the emulators folder inside it (see "Folder layout" near the top).
    if args.dir:
        chosen = Path(args.dir).expanduser().resolve()
    elif (app_root := app_download_folder()):
        if not app_root.is_dir():                    # e.g. a drive that isn't mounted
            ap.error(f"the app's download folder {app_root} isn't there (is the drive connected?). "
                     f"Connect it, or choose a folder with --dir.")
        chosen = app_root.resolve()
        print(f"Download folder: {chosen} (set in the app; use --dir for another)")
    elif is_emulators_folder("Emulators"):           # where versions before 1.3.0 saved by default
        chosen = Path("Emulators").resolve()
    else:
        chosen = Path.cwd()
    # Folders of their own: from the command line, else (when the app's download folder is
    # used) from the app's settings, else the defaults inside the download folder.
    own = {}
    for kind, given in (("emulator", args.emulators_dir), ("launcher", args.launchers_dir),
                        ("tool", args.tools_dir)):
        path = Path(given).expanduser().resolve() if given else \
            None if args.dir else app_folder_setting(FOLDER_SETTINGS[kind])
        if path:
            own[kind] = path
            print(f"{({'emulator': 'Emulators', 'launcher': 'Launchers', 'tool': 'Tools'})[kind]} folder: {path}")
    root = set_folders(chosen, own)
    interactive = sys.stdin.isatty()
    prefer_ipv4()
    setup_log(root)
    upgrade_layout(root)
    load_custom_emulators(root)
    token_source = load_github_token()
    if (root / TOKEN_FILE).exists():
        print(f"Note: {root / TOKEN_FILE} is no longer used. The GitHub token is now kept in\n"
              f"      {token_file()} (private to you). Move it there and delete the old file.")

    if args.add_github or args.add_link:
        add_custom_from_cli(ap, args, root)
        return
    if args.list_keys:
        for title, table in [("Emulators", EMULATORS)] + [(s["title"], s["table"]) for s in SIDE_LISTS.values()]:
            print(f"{title}:")
            for k, c in sorted(table.items()):
                print(f"  {k:<20} {c['name']}" + ("  (custom)" if c.get("custom") else ""))
        return
    unknown = [k for k in args.only or [] if kind_of(k)[0] is None]
    if unknown:
        ap.error(f"--only: unknown key(s) {', '.join(unknown)} - see --list-keys")

    sel = load_selection(root)
    if args.select and not interactive:
        ap.error("--select needs an interactive terminal")
    # The GitHub token comes first: if there's none and someone is at the keyboard,
    # wait while they add one, before any other question and before anything is
    # checked with GitHub's low limit. Scheduled runs never wait.
    never_ask_token = False
    quick = args.list or args.verify or args.usage or args.trim     # look at / tidy the folder only
    if not token_source and interactive and not quick and (sel is None or sel["ask_github_token"]):
        token_source = ask_for_github_token(root, sel)
        never_ask_token = _TOKEN_NEVER["set"]
    if args.select or (sel is None and interactive and not quick and not args.only):
        sel = run_picker(root, sel)
    elif sel and sel["_missing"] and interactive and not quick:
        ask_missing_settings(root, sel)
    if never_ask_token and sel is not None:      # "don't ask again" on the very first run
        sel["ask_github_token"] = False
        save_selection(root, sel)

    selected = sel["emulators"] if sel else list(EMULATORS)
    write_reference_files(root, selected, sel)
    if args.list:
        list_local(root)
        return
    if args.verify:
        sys.exit(0 if verify_all(root) else 1)
    if args.usage:
        show_usage(root)
        return
    if args.trim:
        keep = max(0, args.keep) if args.keep is not None else (sel["keep_archived"] if sel else 0)
        if not keep:
            sys.exit("--trim: the number of old versions to keep is 'all'. Give one with --keep N "
                     "(or set it with --select / in the app).")
        try:
            with contextlib.nullcontext() if args.check else COLLECTION_LOCK.hold(root):
                n, freed = trim_archives(root, keep, dry_run=args.check)
        except FolderBusy as e:
            sys.exit(f"--trim: {e}")
        if args.check:
            print(f"Would remove {n} old version(s), freeing {human(freed)} (keeping the last {keep} of each).")
        else:
            print(f"Removed {n} old version(s), freed {human(freed)} (kept the last {keep} of each).")
        return
    if not args.offline:
        check_online()
    if sel is None and not args.only:
        print("No saved selection: checking every emulator. Run with --select to choose.")

    # The launchers and tools for this run: {"launcher": {key: versions}, "tool": {...}}
    saved = {kind: (sel or {}).get(side["sel"]) or {} for kind, side in SIDE_LISTS.items()}
    if args.only:
        keys = [k for k in args.only if k in EMULATORS]
        sides = {kind: {k: saved[kind].get(k, "stable") for k in args.only if k in side["table"]}
                 for kind, side in SIDE_LISTS.items()}
    else:
        keys, sides = selected, {kind: dict(chosen) for kind, chosen in saved.items()}
    for kind, skip, versions in (("launcher", args.no_launchers, args.launcher_versions),
                                 ("tool", args.no_tools, args.tool_versions)):
        if skip:
            sides[kind] = {}
        elif versions:
            sides[kind] = {k: versions for k in sides[kind]}
    oses = [o for o in ALL_OSES if o.lower() in args.os] if args.os else (sel["oses"] if sel else ALL_OSES)
    formats = args.linux_formats or (sel["linux_formats"] if sel else LINUX_FORMATS)
    SETTINGS["cpu"] = args.cpu or (sel["cpu"] if sel else list(CPU_TYPES))
    SETTINGS["keep_archived"] = max(0, args.keep) if args.keep is not None else \
        (sel["keep_archived"] if sel else 0)
    SETTINGS["unpack"] = args.unpack if args.unpack is not None else bool(sel and sel["unpack"])
    SETTINGS["jobs"] = max(1, args.jobs)
    SETTINGS["layout"] = sel["layout"] if sel else "by_os"
    if args.no_progress:
        PROGRESS["enabled"] = False
    if args.extras:
        SETTINGS["extras"] = [] if "none" in args.extras else \
            list(EXTRA_TYPES) if "all" in args.extras else args.extras
    else:
        SETTINGS["extras"] = sel["extras"] if sel else []
    SETTINGS["retroarch_cores"] = args.retroarch_cores if args.retroarch_cores is not None else \
        bool(sel and sel["retroarch_cores"])

    # Data hoard: everything (but only your OSes), both channels
    if args.hoard or args.hoard_lite:
        if not args.only:
            keys = [k for k, c in EMULATORS.items() if not c.get("retired") and not c.get("manual")]
            sides = {kind: {k: "both" for k, c in side["table"].items() if not c.get("manual")}
                     for kind, side in SIDE_LISTS.items()}
        else:
            sides = {kind: {k: "both" for k in chosen} for kind, chosen in sides.items()}
        formats = list(LINUX_FORMATS)
        SETTINGS["cpu"] = list(CPU_TYPES)
        SETTINGS["extras"] = list(EXTRA_TYPES) if args.hoard else []
        SETTINGS["retroarch_cores"] = bool(args.hoard)
        SETTINGS["hoard"] = True
        args.both_channels = True
        print(f"DATA HOARD{'' if args.hoard else ' LITE'}: {len(keys)} emulator(s), {len(sides['launcher'])} "
              f"launcher(s) and {len(sides['tool'])} tool(s), stable + nightly, {', '.join(oses)}"
              + (", with extras" if args.hoard else ", no extras"))

    if args.explain:                  # look only: no lock needed, nothing is written
        for job in run_jobs(args, root, keys, sides):
            if isinstance(job, str):
                print(f"\n---- {job} ----")
                continue
            cfg, _base, nightly = job
            try:
                explain(cfg, nightly, oses, formats)
            except Exception as e:
                print(f"  !! {cfg['name']}: {e}")
        return

    while True:
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Checking {len(keys)} emulator(s)"
              + "".join(f", {len(sides[kind])} {side['one']}(s)" for kind, side in SIDE_LISTS.items()
                        if sides[kind])
              + f" for {', '.join(oses)} -> {root.parent}")
        print(f"GitHub token: found in {token_source}" if token_source else
              f"GitHub token: none - GitHub allows 60 checks an hour (paste one into {token_file()})")
        if not args.check:
            LOG.info(f"GitHub token: {'found' if token_source else 'none'}")
        try:
            with contextlib.nullcontext() if args.check else COLLECTION_LOCK.hold(root):
                run_once(args, root, keys, oses, formats, sides)
        except FolderBusy as e:
            print(f"Skipped this run: {e}.")
            LOG.warning(f"run skipped: {e}")
            if not args.watch:
                sys.exit(1)
        write_reference_files(root, selected, sel)
        if not args.watch:
            break
        print(f"\nSleeping {args.watch} hour(s)... (Ctrl+C to stop)")
        try:
            time.sleep(args.watch * 3600)
        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
