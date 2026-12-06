# Building Emu Tracker

All build output goes to `dist/`. The version comes from `__version__` in `emu_gui.py`.

| Package | Command | Build on | Runs on | Tested |
|---|---|---|---|---|
| Nix / NixOS | `nix build` (or `nix run`) | NixOS / any Nix | NixOS / Nix | ✅ |
| `.deb` (native) | `packaging/deb/build.sh` (NixOS: `nix-shell -p dpkg --run packaging/deb/build.sh`) | anywhere with `dpkg-deb` | Debian 13+, Ubuntu 24.10+ | ✅ Debian 13 |
| `.rpm` (native) | `packaging/rpm/build.sh` (needs podman or `CONTAINER=docker`; builds in a Fedora container) | any Linux with podman/docker | Fedora 39+, openSUSE Tumbleweed / Leap 16 | ✅ Fedora 45, Tumbleweed |
| Arch (native) | `packaging/arch/build.sh`, then `sudo pacman -U dist/emu-tracker-*-any.pkg.tar.zst` | Arch | Arch and derivatives | ✅ Arch |
| AppImage | `packaging/appimage/build.sh` (needs podman or `CONTAINER=docker`) | any Linux with podman/docker | most distros from ~2022 on (glibc 2.35+) | ✅ Debian 12, Arch |
| Windows | `packaging\windows\build.ps1` | Windows | Windows 10/11 | ❌ not yet |
| macOS | `packaging/macos/build.sh` | macOS | macOS (the Mac's own CPU type) | ❌ not yet |

Notes
- The native `.deb`, `.rpm` and Arch packages are pure Python and use the distro's own PySide6, so they
  are tiny (~130 KB). The AppImage, Windows and macOS builds bundle Python + Qt (~50 MB).
- The AppImage is built in an Ubuntu 22.04 container: an AppImage only runs on systems with a
  glibc at least as new as the one it was built against, so it is built on an old one.
- Bundled builds can run the command-line tracker as `emu-tracker cli [options]`
  (on Windows this prints nothing, as the .exe is a GUI app).
- `packaging/make_icons.py` redraws `assets/emu-tracker.png` / `.ico`.
- Bundled builds include Qt / PySide6 (LGPL-3.0); their licence files are copied into the
  AppImage (`usr/share/licenses/emu-tracker`).

## Publishing on GitHub (switches on app updates and the online emulator list)

1. Set `APP_REPO = "owner/repo"` near the top of `emu_gui.py`.
2. App update check: publish releases with tags like `v1.1.0`. The app compares the latest
   release's tag with `__version__` once a day (or via Settings > About) and shows a
   "new version available" button linking to the release page.
3. Emulator list: `definitions/emulators.json` on the `main` branch is downloaded once a day.
   Regenerate it after changing `EMULATORS` / `LAUNCHERS` in `emu_tracker.py`:
   `python3 packaging/export_definitions.py`. It is plain JSON, checked entry by entry
   (known keys and sources only, https links only); it can add or change entries, not
   remove them. Set `min_app_version` in it if a change needs a newer app.
