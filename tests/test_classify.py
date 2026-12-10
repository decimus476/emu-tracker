# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The Emu Tracker authors
"""How file names are sorted: OS, CPU type, Linux package type, extras, and which files a run
wants. These rules are guesses from file names, so each case here is a real-world name (or
one shaped like it) that once mattered. When a project's new naming is sorted wrongly, add
its file names here before fixing the rule.

Run from the project folder:  python3 -m unittest discover -s tests
"""
import _isolate  # noqa: F401  (first: throwaway settings folders)
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from emutracker import tracker as T  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "format_list", Path(__file__).resolve().parent.parent / "scripts" / "format_list.py")
FORMAT = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(FORMAT)


class DetectOS(unittest.TestCase):
    def test_names(self):
        cases = {
            "pcsx2-v2.4.0-windows-x64-Qt.7z": "Windows",
            "dolphin-2512-x86_64.AppImage": "Linux",
            "duckstation-x64.AppImage": "Linux",
            "rpcs3-v0.0.38-macos-arm64.7z": "macOS",
            "RetroArch.dmg": "macOS",
            "ppsspp.apk": "Android",
            "app-release.aab": "Android",
            "Delta-iphoneos-arm.deb": "iOS",          # a .deb, but for jailbroken iPhones
            "cemu-2.6-ubuntu-22.04-x64.zip": "Linux",
            "mgba-0.10.5-fedora.rpm": "Linux",
            "ares-darwin-universal.zip": "macOS",     # "darwin" contains "win"
            "melonDS-win_x64.zip": "Windows",
            "xemu-setup.exe": "Windows",
            "Dolphin.msi": "Windows",
            "org.libretro.RetroArch.flatpakref": "Linux",
            "irori-1.5.0-1-x86_64.pkg.tar.zst": "Linux",          # an Arch Linux package
            "irori-sign-in-1.5.0-1-x86_64.pkg.tar.zst": "Linux",
            "emu-1.0-1-any.pkg.tar.xz": "Linux",                  # older Arch packages
            "emu-installer.pkg": "macOS",                         # a plain .pkg is a Mac installer
        }
        for name, want in cases.items():
            with self.subTest(name=name):
                self.assertEqual(T.detect_os(name), want)

    def test_mac_must_be_a_word(self):
        # "machine", "emacs" and the like are not macOS
        self.assertIsNone(T.detect_os("machine-code.zip"))
        self.assertIsNone(T.detect_os("source.tar.gz"))

    def test_default_when_the_name_says_nothing(self):
        self.assertEqual(T.detect_os("retool-2.3.zip", default="Windows"), "Windows")
        self.assertIsNone(T.detect_os("retool-2.3.zip"))

    def test_other_operating_systems(self):
        # FreeBSD's .pkg is not a Mac installer; these stay "Other" even with a default OS
        for name in ("amiberry-v8.5.0-freebsd14-amd64.pkg", "amiberry-v8.5.0-haiku-x86_64.hpkg",
                     "Gearboy-3.8.23-desktop-bsd-x64.zip", "ZEsarUX_freebsd-13.0-freebsd14_amd64.tar.gz"):
            with self.subTest(name=name):
                self.assertIsNone(T.detect_os(name, default="Windows"))
        self.assertEqual(T.detect_os("Amiberry-8.5.0-macOS-universal.dmg"), "macOS")


class DetectCPU(unittest.TestCase):
    def test_names(self):
        cases = {
            "dolphin-x86_64.AppImage": "x64",
            "app-win32-x64.zip": "x64",              # "win32" here is the platform, not the CPU
            "emu-amd64.deb": "x64",
            "emu-win64.zip": "x64",
            "hatari-2.6.1_windows64.zip": "x64",                  # Hatari: "windows64" = 64-bit
            "hatari-2.6.1_windows.zip": None,
            "emu-64bit.zip": "x64",
            "emu-aarch64.AppImage": "arm64",
            "emu-arm64.dmg": "arm64",
            "emu-armv7.tar.gz": "arm32",
            "emu-armhf.deb": "arm32",
            "Ludo-Linux-wayland-arm-0.22.5.tar.gz": "arm32",      # plain "arm" = 32-bit ARM
            "Ludo-Linux-x11-arm64-0.22.5.tar.gz": "arm64",
            "charmed-emu-1.0.zip": None,                          # "arm" inside a word isn't a CPU
            "emu-i686.zip": "x86",
            "emu-win32.zip": "x86",
            "emu-x86.zip": "x86",
            "emu-macos-universal.dmg": "universal",
            "Gopher2600-macOS-AppleSilicon.zip": "arm64",         # Apple's own chips = 64-bit ARM
            "Gopher2600-macOS-Intel.zip": "x64",                  # Intel Macs are 64-bit
            "xenios_macos_apple_silicon.dmg": "arm64",
            "x16emu_macos_m1-r49.zip": "arm64",                   # Apple M1
            "x16emu_macos_intel-r49.zip": "x64",
            "rom-converto-cli-linux-arm7": "arm32",               # ARMv7 = 32-bit ARM
            "emulator-m10.zip": None,                             # "m1" only as a word of its own
            "emu.zip": None,
        }
        for name, want in cases.items():
            with self.subTest(name=name):
                self.assertEqual(T.detect_cpu(name), want)

    def test_x86_needs_a_word_boundary(self):
        self.assertNotEqual(T.detect_cpu("emu-x86_64.zip"), "x86")


class LinuxFormat(unittest.TestCase):
    def test_types(self):
        cases = {"a.AppImage": "appimage", "a.deb": "deb", "a.rpm": "rpm", "a.flatpak": "flatpak",
                 "a.flatpakref": "flatpak", "a.tar.gz": "archive", "a.zip": "archive",
                 "irori-1.5.0-1-x86_64.pkg.tar.zst": "arch", "emu-1.0-1-any.pkg.tar.xz": "arch",
                 "emu-1.0.tar.zst": "archive"}
        for name, want in cases.items():
            with self.subTest(name=name):
                self.assertEqual(T.linux_format(name), want)

    def test_saved_choices(self):
        before = ["appimage", "deb", "rpm", "flatpak", "archive"]     # every type before Arch packages
        self.assertEqual(T.saved_formats(before), T.LINUX_FORMATS)    # "every type" stays every type
        self.assertIn("arch", T.LINUX_FORMATS)
        self.assertEqual(T.saved_formats(["appimage", "deb"]), ["appimage", "deb"])   # narrowed: kept
        self.assertEqual(T.saved_formats(["deb", "snap", "arch"]), ["deb", "arch"])   # unknown names go
        self.assertEqual(T.saved_formats([]), [])
        self.assertEqual(T.saved_formats("deb"), [])                  # not a list: nothing
        # saved by this version (it knew Arch packages) with them left out: stays left out
        self.assertEqual(T.saved_formats(before, known=T.LINUX_FORMATS), before)
        self.assertEqual(T.saved_formats(T.LINUX_FORMATS, known=T.LINUX_FORMATS), T.LINUX_FORMATS)


class Distro(unittest.TestCase):
    """Which package type a distribution installs, from /etc/os-release."""
    def test_package_types(self):
        cases = {
            'ID=arch': "arch",
            'ID=cachyos\nID_LIKE=arch': "arch",
            'ID=endeavouros\nID_LIKE=arch': "arch",
            'ID=manjaro\nID_LIKE=arch': "arch",
            'ID="garuda"\nID_LIKE="arch"': "arch",
            'ID=steamos\nID_LIKE=arch': None,        # SteamOS: read-only system, no pacman installs
            'ID=chimeraos\nID_LIKE=arch': None,
            'ID=ubuntu\nID_LIKE=debian': "deb",
            'ID=fedora': "rpm",
            'ID=opensuse-tumbleweed\nID_LIKE="opensuse suse"': "rpm",
            'ID=nixos': None,
        }
        for text, want in cases.items():
            with self.subTest(os_release=text):
                self.assertEqual(T.distro_package_type(T.parse_os_release(text)), want)

    def test_arch_packages_only_on_arch(self):
        self.assertEqual(T.linux_order_for("arch"), ["arch", "appimage", "flatpak", "archive"])
        for native in ("deb", "rpm", None):
            with self.subTest(native=native):
                self.assertNotIn("arch", T.linux_order_for(native))


class Extras(unittest.TestCase):
    def test_categories(self):
        self.assertEqual(T.extra_category("pcsx2-symbols.7z"), "debug")
        self.assertEqual(T.extra_category("emu.pdb"), "debug")
        self.assertEqual(T.extra_category("SHA256SUMS"), "checksums")
        self.assertEqual(T.extra_category("emu.zip.sig"), "checksums")
        self.assertEqual(T.extra_category("pcsx2-v2.4.0-windows-x64-Qt.7z"), "")


class BuildAssets(unittest.TestCase):
    def items(self, *names):
        return [{"name": n, "url": f"https://example.org/{n}", "size": 1} for n in names]

    def test_exclude_and_always_skip(self):
        cfg = {"name": "X", "exclude": r"apidocs"}
        dropped = []
        with mock.patch.object(T, "DROPPED", dropped):
            assets = T.build_assets(cfg, self.items("x-win64.zip", "x-apidocs.zip", "notes.txt",
                                                    "x-win64.zip"))   # the same name twice
        self.assertEqual([a.name for a in assets], ["x-win64.zip"])
        self.assertEqual([n for n, _why in dropped], ["x-apidocs.zip", "notes.txt"])

    def test_dropped_is_only_kept_while_explaining(self):
        T.build_assets({"name": "X", "exclude": "a"}, self.items("a.zip"))
        self.assertIsNone(T.DROPPED)

    def test_default_os_and_unsorted(self):
        assets = T.build_assets({"name": "X", "default_os": "Windows"}, self.items("tool.zip"))
        self.assertEqual((assets[0].os, assets[0].extra), ("Windows", ""))
        assets = T.build_assets({"name": "X"}, self.items("tool.zip"))
        self.assertEqual((assets[0].os, assets[0].extra), ("Other", "unsorted"))

    def test_real_entries(self):
        # file names from these projects' releases, sorted with their real definitions
        cases = {
            "dosbox_x": {"dosbox-x-mingw64-2026.12.01-osfree-portable.zip": ("Windows", ""),
                         "dosbox-x-macosx-arm64-2026.12.01-osfree.zip": ("macOS", "")},
            "pegasus": {"pegasus-fe_alpha16-113-g3702598c_x11-static.zip": ("Linux", ""),
                        "pegasus-fe_alpha16-113-g3702598c_android64.apk": ("Android", ""),
                        "pegasus-fe_alpha16-113-g3702598_win-mingw-static.zip": ("Windows", "")},
            "amiberry": {"amiberry-v8.5.0-freebsd14-amd64.pkg": ("Other", "unsorted"),
                         "amiberry-v8.5.0-third-party-sources.tar.xz": ("Other", "source")},
            "gearboy": {"Gearboy-3.8.23-mcpb-windows-x64.mcpb": ("Windows", "unsorted"),
                        "Gearboy-3.8.23-libretro-linux-x64.zip": ("Linux", "libretro")},
            "zesarux": {"README": None, "ZEsarUX_windows-13.0.zip": ("Windows", "")},
            "retrodeck": {"RetroDECK-Artifact.tar.gz.7z.001": None, "RetroDECK.flatpak": ("Linux", "")},
        }
        tables = {**T.EMULATORS, **T.LAUNCHERS, **T.TOOLS}
        for key, files in cases.items():
            got = {a.name: (a.os, a.extra) for a in T.build_assets(tables[key], self.items(*files))}
            for name, want in files.items():
                with self.subTest(entry=key, name=name):
                    self.assertEqual(got.get(name), want)


class ChooseFiles(unittest.TestCase):
    """choose_files is step 4 of process(): the decision of what a run downloads."""
    def setUp(self):
        self.settings = mock.patch.dict(T.SETTINGS, {"cpu": ["x64"], "extras": [],
                                                     "retroarch_cores": False})
        self.settings.start()
        self.addCleanup(self.settings.stop)

    def assets(self, *names):
        return T.build_assets({"name": "X"}, [{"name": n, "url": "https://x/" + n} for n in names])

    def wanted(self, assets, oses=("Windows", "Linux"), formats=("appimage",)):
        why, fallbacks, not_wanted = T.choose_files(assets, list(oses), list(formats))
        return {a.name: why[id(a)] for a in assets}, fallbacks, not_wanted

    def test_os_format_and_cpu(self):
        got, fallbacks, _ = self.wanted(self.assets(
            "emu-windows-x64.zip", "emu-windows-arm64.zip", "emu-x86_64.AppImage",
            "emu-x86_64.deb", "emu-macos.dmg"))
        self.assertEqual(got["emu-windows-x64.zip"], "")
        self.assertIn("CPU", got["emu-windows-arm64.zip"])
        self.assertEqual(got["emu-x86_64.AppImage"], "")
        self.assertIn("deb", got["emu-x86_64.deb"])
        self.assertIn("macOS", got["emu-macos.dmg"])
        self.assertEqual(fallbacks, [])

    def test_takes_what_exists_when_no_cpu_matches(self):
        got, fallbacks, _ = self.wanted(self.assets("emu-win32.zip"))   # only a 32-bit build
        self.assertEqual(got["emu-win32.zip"], "")
        self.assertEqual(fallbacks, [("Windows", ["emu-win32.zip"])])

    def test_extras_need_choosing(self):
        assets = self.assets("emu-windows-x64.zip", "emu-windows-x64-symbols.7z")
        got, _, not_wanted = self.wanted(assets)
        self.assertIn("not chosen", got["emu-windows-x64-symbols.7z"])
        self.assertEqual(not_wanted, {"debug": 1})
        with mock.patch.dict(T.SETTINGS, {"extras": ["debug"]}):
            got, _, not_wanted = self.wanted(assets)
        self.assertEqual(got["emu-windows-x64-symbols.7z"], "")
        self.assertEqual(not_wanted, {})


class BestForThisPC(unittest.TestCase):
    def pick(self, host_os, host_cpu, names, order=("appimage", "flatpak", "archive")):
        rel = T.Release("1", "k", [T.Asset(n, "https://x/" + n, T.detect_os(n) or "Other") for n in names])
        with mock.patch.object(T, "HOST_OS", host_os), mock.patch.object(T, "HOST_CPU", host_cpu), \
                mock.patch.object(T, "linux_order", lambda: list(order)):
            best = T.best_for_this_pc(rel)
        return best and best.name

    def test_windows_prefers_portable(self):
        self.assertEqual(self.pick("Windows", "x64", ["emu-setup-x64.exe", "emu-windows-x64.zip",
                                                      "emu-linux-x64.AppImage"]), "emu-windows-x64.zip")

    def test_windows_cpu(self):
        self.assertEqual(self.pick("Windows", "arm64", ["emu-windows-x64.zip", "emu-windows-arm64.zip"]),
                         "emu-windows-arm64.zip")

    def test_linux_package_order(self):
        names = ["emu-x86_64.tar.gz", "emu-x86_64.AppImage", "emu-x86_64.rpm"]
        self.assertEqual(self.pick("Linux", "x64", names), "emu-x86_64.AppImage")
        self.assertEqual(self.pick("Linux", "x64", names, ("rpm", "appimage", "archive")), "emu-x86_64.rpm")

    def test_arch_package_on_arch_only(self):
        names = ["irori-1.5.0-1-x86_64.pkg.tar.zst", "Irori-1.5.0-x86_64.AppImage", "Irori-1.5.0-linux.tar.gz"]
        self.assertEqual(self.pick("Linux", "x64", names, ("arch", "appimage", "flatpak", "archive")),
                         "irori-1.5.0-1-x86_64.pkg.tar.zst")
        self.assertEqual(self.pick("Linux", "x64", names), "Irori-1.5.0-x86_64.AppImage")
        # on another distro an Arch package is never offered, even when it's the only Linux file
        self.assertIsNone(self.pick("Linux", "x64", ["irori-1.5.0-1-x86_64.pkg.tar.zst", "emu-windows-x64.zip"]))

    def test_odd_variants_lose(self):
        self.assertEqual(self.pick("Linux", "x64", ["emu-x86_64-debug.AppImage", "emu-x86_64.AppImage"]),
                         "emu-x86_64.AppImage")

    def test_nothing_runs_here(self):
        self.assertIsNone(self.pick("Linux", "x64", ["emu-windows-x64.zip", "emu.dmg"]))


class Definitions(unittest.TestCase):
    good = {"name": "MyEmu", "source": "github", "repo": "owner/repo"}

    def test_good(self):
        self.assertIsNone(T.validate_definition(self.good))

    def test_every_table_entry_is_valid(self):
        for table in (T.EMULATORS, T.LAUNCHERS, T.TOOLS):
            for key, cfg in table.items():
                if key.startswith("custom_"):
                    continue
                clean = {k: v for k, v in cfg.items() if k in T.DEFINITION_KEYS}
                with self.subTest(key=key):
                    self.assertIsNone(T.validate_definition(clean))

    def test_bad(self):
        cases = [
            ({**self.good, "nonsense": 1}, "unknown keys"),
            ({**self.good, "name": " "}, "no name"),
            ({**self.good, "name": "../../outside"}, "bad name"),     # names become folder names
            ({**self.good, "name": ".."}, "bad name"),
            ({**self.good, "name": "_archive"}, "bad name"),
            ({**self.good, "source": "ftp"}, "unknown source"),
            ({**self.good, "icon": "http://example.org/a.png"}, "https://"),
            ({**self.good, "exclude": "("}, "bad pattern"),
            ("not a dict", "not an object"),
        ]
        for cfg, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, T.validate_definition(cfg) or "")


class GitHubTagFilter(unittest.TestCase):
    """tag_re: a repository that also publishes other things as releases (Provenance's PPSSPP
    engine builds, which GitHub marks "latest") - only releases whose tag matches count."""
    RELEASES = [
        {"tag_name": "alpha", "prerelease": True, "assets": []},
        {"tag_name": "ppsspp-engine-1.20.4-pv1", "prerelease": False, "assets": []},
        {"tag_name": "3.3.1", "prerelease": True, "assets": []},
        {"tag_name": "3.3.0", "prerelease": False, "assets": []},
    ]

    def pick(self, nightly, tag_re=r"^\d+\.\d+"):
        with mock.patch.object(T, "get_json", return_value=self.RELEASES), mock.patch("builtins.print"):
            return T._gh_release("o/r", nightly, None, tag_re)["tag_name"]

    def test_stable_takes_the_newest_matching_release(self):
        self.assertEqual(self.pick(False), "3.3.0")

    def test_prerelease_takes_the_newest_matching_one_of_any_kind(self):
        self.assertEqual(self.pick(True), "3.3.1")

    def test_nothing_matches(self):
        with self.assertRaisesRegex(RuntimeError, "no release"):
            self.pick(False, r"^v\d")

    def test_is_a_valid_key(self):
        self.assertIsNone(T.validate_definition({**Definitions.good, "tag_re": r"^\d"}))
        self.assertIn("bad pattern", T.validate_definition({**Definitions.good, "tag_re": "("}))


class OnlineList(unittest.TestCase):
    """The emulator list the app downloads (definitions/emulators.json): a list older than the
    running version must not undo its built-in one (1.6.0 lost its new logo links that way)."""
    def test_which_lists_are_used(self):
        with mock.patch.object(T, "APP_VERSION", "1.6.1"):
            self.assertFalse(T.definitions_usable({"schema": 1}))                      # before 1.6.1: no stamp
            self.assertFalse(T.definitions_usable({"app_version": "1.6.0"}))           # older
            self.assertTrue(T.definitions_usable({"app_version": "1.6.1"}))            # this version's fixes
            self.assertTrue(T.definitions_usable({"app_version": "1.7.0"}))            # newer
            self.assertFalse(T.definitions_usable({"app_version": "1.7.0", "min_app_version": "1.7.0"}))
            self.assertFalse(T.definitions_usable("not a dict"))

    def test_committed_list_is_tidy_stamped_and_valid(self):
        # edit definitions/emulators.json, then run scripts/format_list.py
        # (packaging/release.sh stamps "app_version")
        path = T.builtin_definitions_path()
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(text, FORMAT.format_list(data), "run python3 scripts/format_list.py")
        self.assertEqual(data["app_version"], T.app_version())
        self.assertEqual(data["schema"], T.DEFINITIONS_SCHEMA)
        tables = T.definitions_tables(data)          # raises on an unknown system code
        self.assertTrue(all(tables[s] for s in ("emulators", "launchers", "tools")))
        used = {c for e in data["emulators"].values() for c in e.get("systems", [])}
        self.assertEqual(used - set(data["systems"]), set())

    def test_downloaded_list_with_a_new_system(self):
        data = {"schema": T.DEFINITIONS_SCHEMA, "systems": {"newsys": "Some New Console"},
                "emulators": {"newemu": {"name": "NewEmu", "source": "github", "repo": "o/r",
                                         "systems": ["newsys"]},
                              "bademu": {"name": "BadEmu", "source": "github", "repo": "o/r",
                                         "systems": ["nosuchcode"]}}}
        saved = dict(T.EMULATORS)
        self.addCleanup(lambda: (T.EMULATORS.clear(), T.EMULATORS.update(saved)))
        added, _changed, problems = T.apply_definitions(data)
        self.assertEqual(added, ["newemu"])
        self.assertEqual(T.EMULATORS["newemu"]["systems"], ["Some New Console"])
        self.assertTrue(any("nosuchcode" in p for p in problems))

    def test_old_format_refused(self):
        with self.assertRaises(ValueError):
            T.apply_definitions({"schema": 1, "emulators": {}})


class Versions(unittest.TestCase):
    def test_version_tuple(self):
        self.assertEqual(T.version_tuple("v1.10.2"), (1, 10, 2))
        self.assertGreater(T.version_tuple("1.10.0"), T.version_tuple("1.9.9"))
        self.assertEqual(T.version_tuple(""), ())


class ForgejoNotesLinks(unittest.TestCase):
    """A Forgejo release with no attached files: its download links come from the notes,
    https only (a plain http:// link could be changed on the way)."""
    def test_https_links_only(self):
        rel = {"tag_name": "v1.0", "name": "v1.0", "assets": [], "published_at": "2026-11-01T00:00:00Z",
               "html_url": "https://codeberg.org/o/r/releases/tag/v1.0",
               "body": "Get it: https://example.org/dl/app-1.0-linux-x86_64.AppImage and "
                       "http://example.org/dl/app-1.0-windows-x64.zip"}
        with mock.patch.object(T, "get_json", return_value=rel):
            got = T.fetch_forgejo({"name": "App", "source": "forgejo", "host": "https://codeberg.org",
                                   "repo": "o/r"}, False)
        self.assertEqual([a.url for a in got.assets], ["https://example.org/dl/app-1.0-linux-x86_64.AppImage"])


if __name__ == "__main__":
    unittest.main()
