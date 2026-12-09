# Building Emu Tracker

All build output goes to `dist/`. The version comes from `__version__` in `src/emutracker/__init__.py`.

| Package | Command | Build on | Runs on | Tested |
|---|---|---|---|---|
| Nix / NixOS | `nix build` (or `nix run`) | NixOS / any Nix | NixOS / Nix | ✅ |
| `.deb` (native) | `packaging/deb/build.sh` (NixOS: `nix-shell -p dpkg --run packaging/deb/build.sh`) | anywhere with `dpkg-deb` | Debian 13+, Ubuntu 24.10+ | ✅ Debian 13 |
| `.rpm` (native) | `packaging/rpm/build.sh` (needs podman or `CONTAINER=docker`; builds in a Fedora container) | any Linux with podman/docker | Fedora 39+, openSUSE Tumbleweed / Leap 16 | ✅ Fedora 45, Tumbleweed |
| Arch (native) | `packaging/arch/build.sh`, then `sudo pacman -U dist/emutracker-*-any.pkg.tar.zst` | Arch | Arch and derivatives | ✅ Arch |
| AppImage | `packaging/appimage/build.sh` (needs podman or `CONTAINER=docker`) | any Linux with podman/docker | most distros from ~2022 on (glibc 2.35+) | ✅ Debian 12, Arch |
| Windows | `packaging\windows\build.ps1` | Windows | Windows 10/11 | CI: starts and runs; not on a real PC yet |
| macOS | `packaging/macos/build.sh` | macOS | macOS (the Mac's own CPU type; CI builds Apple Silicon and Intel) | CI: starts and runs; not on a real Mac yet |

Notes
- The native `.deb`, `.rpm` and Arch packages are pure Python and use the distro's own PySide6, so they
  are small (about 600 KB, mostly the icon). The AppImage, Windows and macOS builds bundle Python + Qt (~50 MB).
- The `.rpm` is built in a Fedora container and depends on `python3dist(pyside6)`, which both
  Fedora (`python3-pyside6`) and openSUSE (`python3xx-pyside6`) provide, so one package fits both.
- The AppImage is built in an Ubuntu 22.04 container: an AppImage only runs on systems with a
  glibc at least as new as the one it was built against, so it is built on an old one.
- Bundled builds can run the command-line tracker as `emutracker cli [options]`
  (on Windows this prints nothing, as the .exe is a GUI app).
- `packaging/make_icons.py` redraws `assets/emutracker.png` / `.ico`.
- Bundled builds include Qt / PySide6 (LGPL-3.0); their licence files are copied into the
  AppImage (`usr/share/licenses/emutracker`).

## Releases and the online emulator list

The app checks this GitHub repository (`APP_REPO` in `src/emutracker/thispc.py`) for two things.

**Making a release.** One command sets the version, stamps the emulator list, runs the tests,
commits and tags; then push what it prints:

```sh
packaging/release.sh 1.7.0
git push origin main && git push origin v1.7.0
```

The tag must match `__version__` (with a `v` in front), or the release job stops. The workflow
(`.github/workflows/build.yml`) builds every package and publishes the GitHub Release with them
attached. Don't use GitHub's "Create a new release" button: the workflow creates the release
itself and fails if one already exists.

**App update check.** Once a day (or via Settings > About > Check for app updates) the app
compares the latest release's tag with its own `__version__`, and shows a "new version
available" button linking to the release page when there's a newer one.

**The emulator list.** `definitions/emulators.json` is the list itself: the app ships with it,
and downloads the copy on the `main` branch once a day, so entries can be added or fixed without
a new release. Edit it by hand (system names are short codes from its `"systems"` table; `"why"`
holds notes for maintainers), then tidy it and commit:

```sh
python3 scripts/format_list.py
```

It is plain JSON, checked entry by entry (known keys and sources only, https links only); it can
add or change entries, not remove them. Apps newer than its `"app_version"` (stamped by
`release.sh`) keep their own built-in list, which is at least as new; apps from
`"min_app_version"` up to that version use it. Raise `"min_app_version"` if a change needs a
newer app.

**Forks:** set `APP_REPO = "owner/repo"` to your own repository, so update checks and the
emulator list come from there (or, to try it without changing the code, set the
`EMUTRACKER_REPO` environment variable to `owner/repo`).
