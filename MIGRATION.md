# Upgrading Sublarr

1. Back up the `/config` volume. It holds the database, settings and logs.
2. Read the [CHANGELOG](CHANGELOG.md) for changes since your version.
3. Pull the new image and recreate the container:

   ```bash
   docker compose pull
   docker compose up -d
   ```

Database migrations run automatically on startup. If one fails, check `docker logs sublarr`,
restore your backup and [report the issue](https://github.com/Abrechen2/sublarr/issues/new?template=bug.yml).
