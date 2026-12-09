# SPDX-License-Identifier: GPL-3.0-or-later
# Emu Tracker's command line in a container, for servers and NAS boxes (Unraid, Synology,
# TrueNAS, any Docker or Podman host). Run on a schedule; see packaging/docker/README.md.
#
#   docker build -f packaging/docker/Dockerfile -t emutracker .
#
# Folders:  /data    the collection (emulators/, launchers/, tools/)
#           /config  settings, the GitHub token file and the cache
FROM docker.io/library/python:3.12-slim

# 7-Zip checks and unpacks .7z downloads (else py7zr would be needed); ca-certificates for HTTPS
RUN apt-get update \
 && apt-get install -y --no-install-recommends 7zip ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY emutracker.py /app/
COPY src/ /app/src/
COPY definitions/emulators.json /app/definitions/
COPY packaging/docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh

ENV PUID=1000 PGID=1000 UMASK=022 \
    XDG_CONFIG_HOME=/config XDG_CACHE_HOME=/config/cache HOME=/config \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
VOLUME ["/data", "/config"]

LABEL org.opencontainers.image.title="Emu Tracker" \
      org.opencontainers.image.description="Downloads emulators, launchers and tools from their official release pages and keeps an archive of them (command line)" \
      org.opencontainers.image.source="https://github.com/decimus476/emutracker" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
