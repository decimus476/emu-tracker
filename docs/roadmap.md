# Emu Tracker roadmap

The plan agreed on 7 December 2026. Tick items off as they land, and keep this file up to date when
a decision changes. Every session working on Emu Tracker should read it (CLAUDE.md links here).

## Direction

- **For the maintainer first, the public second.** Decisions favour the maintainer's own collection
  and machines; things only strangers would need come last.
- **An archival tool only.** It collects emulators, launchers and tools from their official release
  pages and keeps an archive going forward from when you start: the current builds plus the last
  N old versions. Fetching a project's older releases (backfilling) may come later as an opt-in.
- **Maintained regularly:** a monthly routine, driven by the weekly List health check.
- **Legal line:** official sources only; never games, BIOS files, firmware or keys. Entries whose
  source is taken down are retired, not removed.
- **Outside contributions are welcome** under the list rules below, through issue templates for
  "suggest an entry" and "broken entry".

## List rules

- **Add** an entry when the project has official downloads (not source code only), a release in
  the last 2 years, and fits the scope (emulators, launchers, tools; nothing that ships games,
  BIOS files or keys).
- **QUIET** badge: no release in 2 years.
- **Retire** an entry when its source is gone, archived or taken down. Its files stay; it's no
  longer checked.
- **Review** quiet and archived entries once a quarter.

## Weekly List health check

A scheduled GitHub Actions workflow checks every entry without downloading (like `--explain`),
using the workflow's own token.

- **Broken:** the source fails, the newest release has no files, or a main download is sorted into
  "Other".
- **For review:** QUIET, archived repositories, sources failing 3 weeks in a row.
- Reported in **one GitHub issue, "List health"**, rewritten each week: it opens (or reopens) when
  something is wrong and closes itself when everything passes.

## Releases

- **Two channels.** List changes (`definitions/emulators.json`) reach every app within a day, with
  no release. Code changes need a release: made in the monthly routine, or at once for serious bugs.
- **Version numbers:** patch = bug fixes; minor = new features, list-format or folder changes (raise
  the list's minimum app version when old apps can't read it); major = changes that break existing
  setups.
- **One command:** `packaging/release.sh X.Y.Z` sets the version, stamps the list, runs the tests,
  commits and tags. The maintainer pushes.
- **Release notes:** what's new goes under "Unreleased" in `CHANGELOG.md` as it's done;
  `release.sh` turns that into the version (and stops if it's empty). The release on GitHub and
  the app's notes are that section.
- The macOS builds stay required for a release. If the Apple Silicon job waits too long for a
  GitHub runner, use "Re-run failed jobs".
- Python 3.10 stays the oldest supported version (the AppImage is built on Ubuntu 22.04).

## Docker

- One image, **command line only** (no GUI): `ghcr.io/decimus476/emutracker`, built at each
  release for x86-64 and ARM64, with 7-Zip. The browser UI is a separate project (below).
- Files are written as `PUID` / `PGID` (Unraid's 99:100 in its template).
- The GitHub token can come from `EMUTRACKER_GITHUB_TOKEN` (the token file still works).
- Started on a schedule: Unraid's User Scripts plugin nightly (e.g. 4 am); cron or a systemd timer
  elsewhere. The README gets an Unraid template, a `compose.yaml` and a Podman / `docker run`
  example.
- The first run is interactive (`--select`), saving `selection.json` in the collection.
- The app and the container are kept apart by timing (the container runs at night). The collection
  lock is tested over SMB on the maintainer's network; a network-aware lock is built only if that
  test shows the lock isn't shared.

## Web UI (separate project)

A web version of the app for Docker / Podman (Unraid and other NAS boxes) lives in its own
repository, **`decimus476/emutracker-web`**, with its own versions, image
(`ghcr.io/decimus476/emutracker-web`), issues and roadmap (agreed 8 December 2026). Its image is
built on this project's released image, pinned to a version, so this repository needs no changes
for it. It started from **copies** of a few pieces of the desktop app (see CLAUDE.md, "Copied
into emutracker-web"): when those change here, change the web UI too or open an issue there.
It works on its own or alongside the desktop app. Until the SMB lock test is done, its docs
recommend using one at a time when both use the same storage location (the lock may not work
over a network share).

## Work, in order

- [x] **1.6.1**: the icon fix (lists older than the running version are ignored). Released.
- [x] **Repository only (no release):** the weekly List health check, the list rules in CLAUDE.md
      and the README, issue templates for suggestions and broken entries.
- [x] **1.7.0**: released (then 1.7.1); only the SMB lock test below is still open.
      Everything below, in small steps on `main`, tests passing after each step.
      CI builds every package on each push, so steps can be tried before the release. The
      maintainer's own machine stays on 1.6.1 until 1.7.0 is released.
  - [x] **Release script** `packaging/release.sh`.
  - [x] **Identity rename to `emutracker`:** the command, package names (Nix, .deb, .rpm, Arch,
        each replacing `emu-tracker`), app ID, desktop file and icon name; settings and cache
        folders on every OS (moved once at the first start); the collection's `.emutracker.lock`
        and `emutracker.log` (the old log renamed once; the old lock is not honoured). Backup files
        from older versions are still accepted. The GitHub repository and the display name
        "Emu Tracker" stay.
  - [x] **Launch files `emutracker.py` and `emutracker_gui.py`**, with the code in
        `src/emutracker/` (moved in as it is). No forwarding files with the old names.
  - [x] **Token from `EMUTRACKER_GITHUB_TOKEN`.**
  - [x] **Docker image** with `PUID` / `PGID`, the release workflow building it, and the docs.
  - [ ] **SMB lock test** on the maintainer's network: `scripts/lock_check.py` is ready (hold on
        the server, try on the desktop through the share); needs the published 1.7.0 image.
  - [x] **The list as the single source:** `definitions/emulators.json`, with short system codes
        defined once in a `"systems"` table and a `"why"` note on entries that need explaining.
        The Python tables and the export step go. The list's minimum app version becomes 1.7.0,
        so 1.6.x apps ignore the new format and use their built-in list.
  - [x] **GUI tests**: the headless checks used in development, made permanent.
  - [x] **Split the command-line code** into modules in `src/emutracker/`.
  - [x] **Split the GUI** into modules.
  - [x] **Try CI's packages**, then `packaging/release.sh 1.7.0`.
  - [x] **The maintainer's NixOS config:** rename the flake input, module and file to
        `emutracker`, then update and rebuild.
- [x] **1.8.0**: custom entries from more sites, needed by emutracker-web 0.1.0 (its step 5).
      Core, `--add-project` and the desktop app's **+ Custom** window (Project link / Direct
      download links, checked before adding) done; released as v1.8.0. Planned as:
      `load_custom` / `add_custom_emulator` accept `"source": "gitlab"` and `"forgejo"` (with
      `host` + `repo`) and `"sourceforge"` (with `project`), checked like the GitHub ones, with
      a helper that turns a pasted link into such an entry (the counterpart of `github_repo`).
      Versions before 1.8.0 skip entries they don't know, **and when they add or remove a custom
      entry they save the file without them** (found in review). From 1.8.0, `save_custom` keeps
      entries it can't use, so later kinds survive. For the release notes: after adding GitLab /
      Codeberg / SourceForge entries, update every Emu Tracker using that collection to 1.8.0
      (or don't add / remove custom entries in an older one). Tests in
      `test_files.py`; the window in `test_gui.py`.
- [x] **1.9.0**: deleting files by hand, needed by emutracker-web's Files window. Released as v1.9.0.
  - [x] Core: `stored_files`, `delete_file`, `delete_all` (`delete.py`; manifest and checksums
        kept in step, inside the collection lock). Tests in `test_files.py`.
  - [x] Desktop app: **Files** on each card (Show in folder, Delete, Delete all files, Delete and
        unfollow); card buttons Notes, Files, Folder, Unfollow (Update, when waiting, left of the channel box); coloured buttons the same in every
        theme (green = download, purple = update). Tests in `test_gui.py`.
  - [x] Command line: `--delete-files KEY…` (`--yes`, `--check` / `--dry-run`).
  - [x] Desktop app: a **Follow** tab like the web UI's (projects + channel + status; systems,
        Linux formats, CPU types, collection, old versions; save bar). The tabs list what you
        follow; Hide became Unfollow. Settings lost the parts that moved.
  - [x] `packaging/release.sh 1.9.0`; emutracker-web moves to `emutracker:1.9.0` (its own repository).
- [x] **1.10.0**: Arch Linux packages as a Linux type of their own. Released as v1.10.0.
  - [x] Core: `arch` in `LINUX_FORMATS` (`.pkg.tar.zst` / `.xz`); "Get for this PC" offers them
        first on Arch and the distros built on it (CachyOS, EndeavourOS, Manjaro...), never
        elsewhere, nor on read-only SteamOS / ChimeraOS; never unpacked. Saved choices of every
        type get the new one (`saved_formats`, with `formats_known` / `linux_formats_known`).
        Tests in `test_classify.py`, `test_archives.py`, `test_files.py`, `test_gui.py`.
  - [x] Desktop app and command line: the **Arch packages** box / `--linux-formats arch`.
  - [x] Classifier: Apple Silicon / M1 = arm64, Intel = x64, arm7 = arm32 (Mac builds named
        that way).
  - [x] `packaging/release.sh 1.10.0`; emutracker-web moves to `emutracker:1.10.0` with its
        change ready (its own repository: `T.saved_formats`, the Arch packages box; web 0.2.0).
- [x] **1.11.0**: telling you about new versions, and release notes in the app. Released as v1.11.0.
  - [x] `CHANGELOG.md` (1.9.0 onwards), `packaging/changelog.py`: `release.sh` needs notes
        under "Unreleased"; the release workflow publishes that section as the release's text.
  - [x] Desktop app: **New version** at the far left of the bottom bar after the daily check,
        remembered until you update (`cfg["app_update"]`); a click shows every newer version's
        notes and the download page. Settings > About > **Release notes** for your version.
        Core: `T.app_releases`, `T.app_releases_markdown`. Tests in `test_releases.py`, `test_gui.py`.
  - [x] emutracker-web: the same for its own releases (its repository; its tags get GitHub
        releases with notes from its own `CHANGELOG.md`; web 0.3.0).
  - [x] `packaging/release.sh 1.11.0`.

## Maybe later

Not planned for a version; worth doing if the need shows.

- **Fewer widgets in the desktop app.** With 151 entries, one window holds about 6,900 widgets
  (measured December 2026): the cards about 3,500 (some 23 each) and the Follow tab about 3,200,
  most of them in the channel drop-down of every row (each carries a hidden pop-up list and
  scroll bars). Restyling them all (a theme switch, start-up) takes about 3 seconds on a slow
  machine, and the count grows with the list. Two changes would cut it without changing the look:
  - Follow tab: draw each row's channel as text and make a drop-down only when it's clicked (an
    item delegate, as large Qt tables do); about 2,000 widgets fewer.
  - Cards: build a card's details only when it's first shown or expanded.
- **"Update now" in the desktop app.** The app already finds its own new versions (1.11.0); this
  would also install them when you choose to, never by itself. What's possible depends on how the
  app was installed:
  - AppImage: replace the file and restart, when its folder is writable. The easiest; do it first.
  - Windows `.zip`: a small helper swaps the files after the app closes (Windows locks running
    programs), then starts it again. Needs a try on a real PC.
  - macOS `.dmg`: probably the same way, but the security checks on unsigned apps may get in the
    way. Keeps the notice until tried on a real Mac.
  - `.deb`, `.rpm`, Arch and Nix packages: no self-update. The notice stays, with the download
    or the right update command for that system.
  - Each download is checked against a checksum before it replaces anything, and the old version
    stays in place if any step fails.
