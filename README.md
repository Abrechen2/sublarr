<div align="center">

<img src="logo.png" alt="Sublarr logo" width="140" />

# Sublarr

**Self-hosted subtitle manager for anime and media libraries.**

</div>

- **Finds the right subtitle.** Searches dozens of subtitle providers, drops results for the wrong episode and scores the rest, preferring styled ASS.
- **Built for anime.** AniDB absolute episode order, optional Shoko Server mapping, signs/songs tracks and dubtitle detection.
- **Fixes what you have.** Sync, convert, edit and repair subtitles, including legacy encodings and files saved for the wrong episode.
- **Fits your stack.** Sonarr and Radarr webhooks, Jellyfin, Emby, Plex and Kodi refresh, or standalone folder watching without any *arr.
- **[Subtitle Studio](docs/SUBTITLE-STUDIO.md)** (optional). Transcribe with Whisper, translate, check and retime subtitles next to the video.

<p align="center">
  <img src="assets/screenshots/series-detail.webp" alt="Series view with subtitle status per episode" width="900" />
</p>

<p align="center">
  <a href="docs/SUBTITLE-STUDIO.md"><img src="docs/studio-analysis.png" alt="Subtitle Studio flags an English line in German subtitles" width="900" /></a>
</p>

## Install

Save as `docker-compose.yml`:

```yaml
services:
  sublarr:
    image: ghcr.io/abrechen2/sublarr:latest
    container_name: sublarr
    ports:
      - "5765:5765"
    volumes:
      - ./config:/config        # database, backups, logs
      - /path/to/media:/media   # same path your media server sees
    environment:
      - PUID=1000
      - PGID=1000
    restart: unless-stopped
```

```bash
docker compose up -d
```

Open <http://localhost:5765> and follow the setup wizard. The user given by `PUID`/`PGID` needs read and write access to your media. On Unraid, search for **Sublarr** in Community Applications.

To react to imports, add a webhook in Sonarr or Radarr (*Settings → Connect*) pointing to `http://sublarr:5765/api/v1/webhook/sonarr` (or `/radarr`) for *On Import* and *On Upgrade*, with the header `X-Api-Key` set to the webhook secret shown under *Settings → Connections* in Sublarr.

Good to know: access is protected by one shared password (no user accounts), Docker is the supported way to run it, and translation is off until you configure a backend. Keep backups of your subtitles before enabling automation. More under [scope and limitations](https://sublarr.de/docs/getting-started/scope-and-limitations/).

## Links

- [Website](https://sublarr.de/en/) · [Documentation](https://sublarr.de/docs/) · [Privacy](https://www.abrechen2.de/en/sublarr/privacy/)
- [First 10 minutes](https://sublarr.de/docs/getting-started/first-10-minutes/) · [Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md)
- [Discord](https://discord.gg/WjatsKzHXz) · [Discussions](https://github.com/Abrechen2/sublarr/discussions) · [Reddit](https://www.reddit.com/r/Sublarr/)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Donate](https://www.paypal.com/donate?hosted_button_id=GLXYTD3FV9Y78)

AI coding assistants are used in development.

## License

[GPL-3.0](LICENSE). Sublarr is not affiliated with the *arr projects or any subtitle provider.

---

<div align="center">

A project by <a href="https://www.abrechen2.de/en/"><code>&lt;abrechen2 /&gt;</code></a>

</div>
