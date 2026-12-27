# Sublarr on Unraid

The Community Applications (CA) template for Sublarr lives in its own
dedicated templates repo (CA's preferred layout):

👉 **[github.com/Abrechen2/docker-templates](https://github.com/Abrechen2/docker-templates)**

Published template:

- [`my-sublarr.xml`](https://raw.githubusercontent.com/Abrechen2/docker-templates/main/my-sublarr.xml)

## Install

**Community Applications:** open the **Apps** tab in Unraid, search for
**Sublarr** and click **Install**.

Sublarr is self-contained — it stores everything in an embedded SQLite
database, so **no separate database container is required**. After the
container is healthy, open `http://<unraid-ip>:5765` and the first-run
onboarding wizard guides you through language, providers and automation.
Sonarr/Radarr are optional; PostgreSQL and Redis are optional advanced
backends configured via environment variables.
