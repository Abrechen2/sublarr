# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Sublarr, please report it privately via
[GitHub Security Advisories](https://github.com/Abrechen2/Sublarr/security/advisories/new).

**Do not** open a public issue for security vulnerabilities.

Please include:
1. Description of the vulnerability
2. Steps to reproduce
3. Affected version(s)
4. Potential impact

We aim to acknowledge reports within 48 hours and provide a fix within 7 days for critical issues.

## Supported Versions

| Version | Supported |
|---------|-----------|
| Latest release | Yes |
| Older releases | No, please upgrade |

## Security Architecture

### Authentication

Sublarr supports two authentication mechanisms:

1. **API Key Authentication** — Set via `SUBLARR_API_KEY` environment variable. All `/api/v1/` endpoints require the key in the `X-Api-Key` header. Enforced by a global `before_request` hook in `auth.py`.

2. **UI Session Authentication** — Browser-based login with bcrypt-hashed passwords. Session cookies use `HttpOnly`, `SameSite=Lax` flags. Minimum password length: 8 characters.

**Important:** At least one authentication mechanism must be enabled. If both `SUBLARR_API_KEY` is empty and UI auth is disabled, a startup warning is logged and all endpoints are publicly accessible.

### Rate Limiting

- Login endpoint: rate limited per IP (up to 10 requests per minute)
- Repeated API key failures are blocked per IP
- Powered by `flask-limiter` with in-memory or Redis backend

### Input Validation

- **Path traversal prevention:** `is_safe_path()` applied on all file/path endpoints. Validates paths resolve within allowed directories using `os.path.realpath()`.
- **SSRF protection:** `validate_service_url()` blocks `file://`, `ftp://`, cloud metadata, loopback and link-local addresses.
- **Git URL validation:** `validate_git_url()` enforces HTTPS-only and domain allowlist (`github.com`, `gitlab.com`, `codeberg.org`) for plugin installations.
- **Config validation:** Enum fields validate against allowed values, string fields enforce max length (4096 chars).

### Injection Prevention

- **SQL Injection:** All database queries use SQLAlchemy ORM with parameterized queries. No raw SQL with user input.
- **XSS Prevention:** Subtitle files are sanitized before display — ASS/SSA files have Lua scripts and drawing commands stripped, SRT/VTT files have HTML tags sanitized.
- **Command Injection:** No user-supplied data reaches shell calls. External tools (mkvmerge, ffmpeg) receive arguments as list parameters, not shell strings.
- **Prompt Injection:** LLM translation inputs have subtitle lines escaped to prevent embedded newlines from manipulating the prompt structure.

### File Handling

- **ZIP bomb protection:** archives are limited in extracted size and compression ratio.
- **ZIP Slip prevention:** All archive members validated against the target directory before extraction.
- **Subtitle sanitization:** ASS/SSA Lua script stripping, drawing-mode removal, SRT/VTT HTML tag sanitization.

### Cryptography

- **Password hashing:** bcrypt
- **Timing-safe comparison:** `hmac.compare_digest()` for API key and webhook signature verification
- **Outgoing webhooks:** signed with HMAC-SHA256 when a secret is set
- **Incoming webhooks:** require the webhook secret (or, while still allowed, the API key)

### HTTP Security Headers

Applied to all responses via `@app.after_request`:
- `X-Frame-Options: DENY`
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: same-origin`
- `Content-Security-Policy` (script-src self, style-src self unsafe-inline)
- `Permissions-Policy` (camera=(), microphone=(), geolocation=())

### Network Security

- **Service URL validation:** Loopback, link-local and cloud metadata addresses are blocked. Private LAN addresses are allowed, because Sonarr, Radarr and Ollama usually run there
- **Provider download URLs:** Domain allowlist per provider to prevent SSRF via compromised provider APIs
- **Docker container:** Runs as non-root user (`sublarr`), single exposed port (5765)

### Circuit Breaker

Per-provider and per-backend failure isolation using a CLOSED → OPEN → HALF_OPEN state machine with configurable threshold and cooldown. Prevents cascading failures from affecting the entire system.

## Security Configuration Checklist

For production deployments:

- [ ] Set `SUBLARR_API_KEY` to a strong random value (32+ chars)
- [ ] Enable UI auth with a strong password (8+ chars)
- [ ] Use a reverse proxy with HTTPS termination
- [ ] Restrict network access to trusted networks
- [ ] Set `SUBLARR_LOG_LEVEL=WARNING` to reduce log verbosity
- [ ] Regularly update to the latest version
- [ ] Review Docker container permissions (PUID/PGID)
