# Sublarr MCP server

Run the server on the computer running your MCP client. It uses stdio and opens no network port. You need a version of Sublarr with the connector routes and [uv](https://docs.astral.sh/uv/). The first run downloads the Python dependencies.

## Einrichtung

1. In Sublarr mit Passwort oder über den vertrauenswürdigen Proxy anmelden. Unter Einstellungen → Untertitel → Studio → KI-Zugriff über MCP einen eigenen Zugang pro Client anlegen. Mit „Lesen“ starten.
2. ZIP lokal entpacken. Den einmal angezeigten Schlüssel als SUBLARR_MCP_TOKEN und die Basisadresse als SUBLARR_URL in der geschützten Umgebung des Clients hinterlegen. Niemals den Schlüssel im Chat posten. Für einen entfernten Server ist HTTPS erforderlich.
3. Den absoluten Pfad in einem der Beispiele unten einsetzen und den Client neu starten. Zum Test die KI nach der Sublarr-Version fragen.
4. Zugänge laufen nach 30 Tagen ab und lassen sich sofort widerrufen. Vor einer Wiederherstellung Datei, Sprache und Sicherung prüfen. Erst die Freigabe in Sublarr ersetzt die Datei. Die KI kann keine Freigabe erteilen.

Je nach Client können Titel, Dateinamen und Ergebnisse an ein externes KI-Modell gehen. Nur vertrauenswürdige Clients verwenden.

## Setup

Sign in with a password or trusted proxy. In Settings → Subtitles → Studio → MCP, create a separate reader credential for each client. Unzip the bundle and store the one-time token in the client's protected environment. Never paste it into a chat. Set SUBLARR_URL to the instance root including any base path, without /api/v1. Use HTTPS for remote instances or HTTP on localhost. A reverse proxy must pass Authorization to /connector/v1/ without redirecting it to a login page.

### Claude Desktop

Replace both example values and the absolute path. Protect the configuration file from other users. Use the full path to uv if the desktop app cannot find it.

```json
{
  "mcpServers": {
    "sublarr": {
      "command": "uv",
      "args": ["run", "--script", "/absolute/path/server.py"],
      "env": {
        "SUBLARR_URL": "https://sublarr.example.org",
        "SUBLARR_MCP_TOKEN": "REPLACE_WITH_YOUR_CONNECTOR_TOKEN"
      }
    }
  }
}
```

### Codex

Set both environment variables before launching Codex. Add to config.toml and restart.

```toml
[mcp_servers.sublarr]
command = "uv"
args = ["run", "--script", "/absolute/path/server.py"]
env_vars = ["SUBLARR_URL", "SUBLARR_MCP_TOKEN"]
```

Ask for the installed version or run `uv run --script smoke.py` from the extracted directory with both variables set. This checks only read operations. Reviewers and operators also run a repair scan.

## Permissions

- Reader sees version, library titles, missing subtitles, recent jobs, repair progress and Studio models when enabled.
- Reviewer can also inspect sidecar metadata, check supplied text, scan for mismatched episodes and preview damaged files.
- Operator can also request one local restore and check its status. The request expires after ten minutes. Review the warning, path, language and backup in Sublarr before approving. Approval replaces the subtitle and backs up the previous version. Changed files require a new preview. No provider downloads, automatic approvals, deletion or arbitrary API calls are available.

Connected clients may send titles, filenames and results to external AI services. Only connect trusted clients. Credentials expire after 30 days. Revoke a lost credential immediately in the same settings panel. Restart the client after replacing it.
