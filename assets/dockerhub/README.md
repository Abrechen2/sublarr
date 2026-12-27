# Sublarr

Subtitle manager for Sonarr and Radarr. It finds, checks and repairs subtitles for your library, with a focus on anime and on getting the right subtitle for the right episode.

![Series view](https://raw.githubusercontent.com/Abrechen2/sublarr/master/assets/screenshots/series-detail.webp)

## Features

- **Dozens of subtitle providers**, built in or opt-in
- **Right episode:** results for another season or episode are dropped, and a repair scan finds saved subtitles that belong to another episode
- **Anime-aware matching** with absolute episode numbers and ASS-first scoring
- **Sync and repair:** ffsubsync and alass, legacy encodings read correctly
- **Fits your stack:** Sonarr, Radarr, Jellyfin, Emby, Plex, Kodi; optional translation and Subtitle Studio

## Quick start

```yaml
services:
  sublarr:
    image: abrechen2/sublarr:latest
    container_name: sublarr
    ports:
      - "5765:5765"
    volumes:
      - ./config:/config        # database, backups, logs
      - /path/to/media:/media   # your media library (same path your media server sees)
    environment:
      - PUID=1000
      - PGID=1000
    restart: unless-stopped
```

Then open `http://<host>:5765`. New here? [Your first 10 minutes](https://sublarr.de/docs/getting-started/first-10-minutes/).

## Tags

| Tag | What it is |
|---|---|
| `latest`, `stable` | Current release |
| `X.Y.Z` | A specific release |
| `rc-latest` | Newest release candidate |

The same images are on GHCR: `ghcr.io/abrechen2/sublarr`.

## Links

- Website and docs: https://sublarr.de/en/
- Privacy: https://www.abrechen2.de/en/sublarr/privacy/
- Source and issues: https://github.com/Abrechen2/sublarr
- Changelog: https://github.com/Abrechen2/sublarr/blob/master/CHANGELOG.md
- Discord: https://discord.gg/WjatsKzHXz

License: GPL-3.0 · A project by [`<abrechen2 />`](https://www.abrechen2.de/en/)
