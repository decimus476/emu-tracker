# Emu Tracker in a container

The image `ghcr.io/decimus476/emutracker` runs Emu Tracker's **command line** (no window): it
checks every emulator you chose, downloads anything new, archives the old versions and stops.
Run it on a schedule – nightly, say – on a machine that's always on. It works anywhere Docker
or Podman does: Unraid, Synology, QNAP, TrueNAS, any Linux server, Docker Desktop. Images are
built for x86-64 and ARM64 (Raspberry Pi 4/5, ARM NAS boxes), with 7-Zip included.

| Folder in the container | What to map there |
|---|---|
| `/data` | your collection (it holds `emulators/`, `launchers/` and `tools/`) |
| `/config` | Emu Tracker's settings and cache (any empty folder) |

| Setting | |
|---|---|
| `PUID`, `PGID` | the user and group the files are written as (default 1000:1000; Unraid 99:100) |
| `EMUTRACKER_GITHUB_TOKEN` | optional but recommended: without a token GitHub allows 60 checks an hour |
| `UMASK` | permissions of new files (default 022; Unraid 000) |

Anything after the image name is passed to the command line, e.g. `--check` (what's new,
downloading nothing), `--list`, `--verify`, `--select`.

## 1. Choose what to download (once)

The first run asks which emulators, operating systems and CPU types you want, so it needs a
keyboard (`-it`). The answers are saved in your collection (`emulators/selection.json`), and
every later run uses them – the desktop app too, if it uses the same folder. Until this is done
the container refuses to run, rather than download every emulator for every system.

```sh
docker run -it --rm -v /path/to/collection:/data -v /path/to/config:/config \
    -e PUID=1000 -e PGID=1000 ghcr.io/decimus476/emutracker --select
```

Run it again whenever you want to change your choices.

## 2. Run it on a schedule

Avoid running it while you use the desktop app on the same collection (e.g. at 4 am): the two
take turns through a lock file, and over a network share that lock may not be seen by both.

### Unraid

1. Copy [`unraid/emutracker.xml`](unraid/emutracker.xml) to
   `/boot/config/plugins/dockerMan/templates-user/` on your flash drive.
2. **Docker > Add Container**, choose the **emutracker** template, set **Collection** (e.g.
   `/mnt/user/emulation`) and optionally the **GitHub token**, and apply. The container runs
   once and stops; leave its **Autostart** off.
3. Choose what to download (step 1) in the Unraid terminal, with Unraid's settings:
   ```sh
   docker run -it --rm -v /mnt/user/emulation:/data -v /mnt/user/appdata/emutracker:/config \
       -e PUID=99 -e PGID=100 -e UMASK=000 ghcr.io/decimus476/emutracker --select
   ```
4. Install the **User Scripts** plugin, add a script containing
   ```sh
   #!/bin/bash
   docker start -a emutracker
   ```
   and set its schedule to **Custom**: `0 4 * * *` (every night at 4 am). Its log shows what
   each run did; `emutracker.log` in the collection's `emulators/` folder keeps a history.

To update the image: **Docker > Check for Updates**, or `docker pull ghcr.io/decimus476/emutracker`.

### Docker Compose (any host)

Edit the paths and IDs in [`compose.yaml`](compose.yaml), then:

```sh
docker compose run --rm emutracker --select      # step 1, once
docker compose run --rm emutracker               # a normal run
```

and add the normal run to cron (`crontab -e`):

```
0 4 * * *  cd /path/to/compose-folder && docker compose pull -q && docker compose run --rm emutracker
```

### Plain `docker run` or Podman

```sh
docker run --rm -v /path/to/collection:/data -v /path/to/config:/config \
    -e PUID=1000 -e PGID=1000 -e EMUTRACKER_GITHUB_TOKEN=github_pat_... \
    ghcr.io/decimus476/emutracker
```

`podman run` takes the same arguments (add `:Z` to the volumes on SELinux systems such as
Fedora). Schedule it with cron as above, or with a systemd timer.

## Building the image yourself

```sh
docker build -f packaging/docker/Dockerfile -t emutracker .
```

GitHub Actions builds and publishes it for every release (`.github/workflows/build.yml`).
