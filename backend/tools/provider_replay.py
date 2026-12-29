"""Record one real response per provider and replay it (Forgejo #143).

The two providers that failed most often in production (animetosho and
supersubtitles) each get one recorded search, so their adapter contract can be
tested without the live site and its rate limits.

Record again (live, public searches only, no credentials), from ``backend/``:

    python -m tools.provider_replay animetosho
    python -m tools.provider_replay supersubtitles

Nothing of a request but its URL is kept, and nothing of a response but status
and body: no request or response headers, so no cookie can end up in a file.
The URL and the body are scrubbed on top of that, and
``tests/test_provider_replay.py`` fails if something slips through.

Subtitle files are third-party work and are not committed: a recorded download
keeps the archive's member names and replaces every file with invented cues.
"""

from __future__ import annotations

import base64
import io
import json
import re
import sys
import urllib.parse
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import requests

from providers.base import VideoQuery

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "provider_replay"
REDACTED = "REDACTED"
# Torrent details asked per AnimeTosho search, when recording and when replaying.
ANIMETOSHO_DETAIL_CALLS = 2
SYNTHETIC_SUBTITLE = b"1\n00:00:01,000 --> 00:00:02,000\nRecorded placeholder line.\n"

QUERIES = {
    "animetosho": VideoQuery(
        series_title="Sousou no Frieren", season=1, episode=5, languages=["en"]
    ),
    "supersubtitles": VideoQuery(
        series_title="The Last of Us", season=2, episode=2, languages=["hu"]
    ),
}

_SECRET_PARAM = re.compile(
    r"^(api_?key|key|token|access_token|passkey|pass|password|auth|user(name)?|uid|"
    r"cookie|session(_?id)?|secret|signature|sig)$",
    re.I,
)
# JSON fields naming a person, or carrying tracker addresses with per-user keys.
_REDACTED_FIELDS = frozenset(
    {"feltolto", "uploader", "submitter", "username", "user", "email", "magnet_uri", "trackers"}
)
_TEXT_SCRUBS = (
    (re.compile(r"magnet:\?[^\"'\s<>]+"), "magnet:?" + REDACTED),
    (re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"), REDACTED),
    (
        re.compile(r"(?<![\d.])(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}"),
        REDACTED,
    ),
)
_LEAKS = {
    "credential in a URL or field": re.compile(
        r"(?:api_?key|token|passkey|password|secret|session_?id|signature)"
        r"[\"']?\s*(?:=|:)\s*[\"']?(?!REDACTED)[\w%+/-]{6,}",
        re.I,
    ),
    "cookie": re.compile(r"set-cookie|cookie[\"']?\s*:|PHPSESSID|cf_clearance", re.I),
    "authorization header": re.compile(r"authorization|bearer\s+[\w.-]{8,}", re.I),
    "email address": _TEXT_SCRUBS[1][0],
    "private address": _TEXT_SCRUBS[2][0],
    "private path": re.compile(r"/(?:home|Users|mnt|media|root)/[^\s\"']+|[A-Z]:\\+Users", re.I),
    "magnet link": re.compile(r"magnet:\?(?!REDACTED)"),
}


def find_leaks(text: str) -> list[str]:
    """What a recording must not hold, as ``kind: excerpt`` lines."""
    found = [
        f"{kind}: {match.group(0)[:40]}"
        for kind, pattern in _LEAKS.items()
        for match in pattern.finditer(text)
    ]

    def walk(node):
        if isinstance(node, dict):
            for name, value in node.items():
                if name.lower() in _REDACTED_FIELDS and value not in (None, "", [], REDACTED):
                    found.append(f"unredacted field: {name}")
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    try:
        document = json.loads(text)
    except ValueError:
        return found
    walk(document)
    for item in document.get("interactions", []) if isinstance(document, dict) else []:
        walk(item.get("json"))
    return found


def scrub_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    clean = [(k, REDACTED if _SECRET_PARAM.match(k) else v) for k, v in query]
    netloc = parts.netloc.rsplit("@", 1)[-1]  # never keep user:password@
    return urllib.parse.urlunsplit(
        (parts.scheme, netloc, parts.path, urllib.parse.urlencode(clean), "")
    )


def scrub_text(text: str) -> str:
    for pattern, replacement in _TEXT_SCRUBS:
        text = pattern.sub(replacement, text)
    return text


def scrub_json(node):
    if isinstance(node, dict):
        return {
            name: REDACTED if name.lower() in _REDACTED_FIELDS and value else scrub_json(value)
            for name, value in node.items()
        }
    if isinstance(node, list):
        return [scrub_json(item) for item in node]
    return scrub_text(node) if isinstance(node, str) else node


def synthetic_download(body: bytes) -> bytes:
    """The downloaded file with its real shape and invented content."""
    if body[:4] == b"Rar!":
        raise ValueError("a RAR pack cannot be rebuilt; record another episode")
    if not zipfile.is_zipfile(io.BytesIO(body)):
        return SYNTHETIC_SUBTITLE
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            # A fixed date keeps the fixture free of the packer's own metadata.
            member = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            target.writestr(member, b"" if name.endswith("/") else SYNTHETIC_SUBTITLE)
    return out.getvalue()


# AnimeTosho fields no adapter reads, and which make up most of a response:
# file hashes, frame timestamps, torrent/NZB locations and uploader comments.
_UNREAD_FIELDS = frozenset(
    {
        "bt2",
        "comment",
        "crc32",
        "ed2k",
        "info_hash",
        "info_hash_v2",
        "magnet_uri",
        "md5",
        "nzb_url",
        "sha1",
        "sha256",
        "torrent_url",
        "vidframe_timestamps",
    }
)


def slim(node):
    """Drop unread fields, and all but one of the non-subtitle (font) attachments."""
    if isinstance(node, list):
        return [slim(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {name: slim(value) for name, value in node.items() if name not in _UNREAD_FIELDS}
    if isinstance(out.get("attachments"), list):
        subtitles = [a for a in out["attachments"] if a.get("type") == "subtitle"]
        others = [a for a in out["attachments"] if a.get("type") != "subtitle"]
        out["attachments"] = subtitles + others[:1]
    return out


def _interaction(url: str, status: int, body: bytes) -> dict:
    """One scrubbed exchange. JSON and HTML stay readable, files are base64."""
    entry: dict = {"url": scrub_url(url), "status": status}
    try:
        entry["json"] = scrub_json(slim(json.loads(body.decode("utf-8"))))
        return entry
    except (UnicodeDecodeError, ValueError):
        pass
    if body.lstrip()[:1] == b"<":
        page = body.decode("utf-8", errors="replace")
        # Of a detail page the bundle reads the IMDb link only; the rest of the
        # page (forms, scripts, comments by users) is not kept.
        link = re.search(r"imdb\.com/title/tt\d+", page)
        entry["text"] = (
            f'<a href="https://www.{link.group(0)}/">IMDb</a>' if link else "<html></html>"
        )
        return entry
    entry["body_b64"] = base64.b64encode(synthetic_download(body)).decode("ascii")
    return entry


class _Response:
    """The parts of ``requests.Response`` and of ``urlopen``'s result in use."""

    def __init__(self, entry: dict):
        self.status_code = entry["status"]
        if "json" in entry:
            self.text = json.dumps(entry["json"])
            self._body = self.text.encode("utf-8")
        elif "text" in entry:
            self.text = entry["text"]
            self._body = self.text.encode("utf-8")
        else:
            self._body = base64.b64decode(entry["body_b64"])
            self.text = ""

    def json(self):
        return json.loads(self.text)

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Replay:
    """Answers requests from one recording; an unrecorded URL is an error."""

    def __init__(self, name: str):
        data = json.loads((FIXTURE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        self.entries = {entry["url"]: entry for entry in data["interactions"]}
        self.requested: list[str] = []
        self.unrecorded: list[str] = []

    def answer(self, url: str) -> _Response:
        url = scrub_url(url)
        self.requested.append(url)
        if url not in self.entries:
            self.unrecorded.append(url)
            raise LookupError(f"not in the recording: {url}")
        return _Response(self.entries[url])

    # requests.Session.get, for the built-in providers
    def get(self, url, params=None, **kwargs):
        return self.answer(requests.Request("GET", url, params=params).prepare().url)

    def close(self):
        pass

    @contextmanager
    def urlopen(self):
        """Stand in for ``urllib.request.urlopen``, for the hub bundles."""
        with patch(
            "urllib.request.urlopen", lambda request, *a, **kw: self.answer(request.full_url)
        ):
            yield self


def build_supersubtitles():
    from providers.hub import BUNDLES_DIR, build_provider_class, discover_bundles

    bundle = next(b for b in discover_bundles(BUNDLES_DIR) if b[0] == "supersubtitles")
    provider = build_provider_class(*bundle)(**{"hub.supersubtitles.request_delay_ms": "0"})
    provider.initialize()
    return provider


def pick_download(results):
    """A single-episode result if there is one; season packs are often RAR."""
    singles = [r for r in results if not r.provider_data["payload"].get("is_pack")]
    return (singles or results)[0]


def _record_animetosho() -> list[dict]:
    from providers import animetosho

    provider = animetosho.AnimeToshoProvider()
    provider.initialize()
    real_get = provider.session.get
    interactions = []

    def get(url, **kwargs):
        response = real_get(url, **kwargs)
        # The URL as asked, not ``response.url``: the feed redirects to another
        # domain, and replay has to match what the adapter requests.
        asked = requests.Request("GET", url, params=kwargs.get("params")).prepare().url
        interactions.append(_interaction(asked, response.status_code, response.content))
        return response

    provider.session.get = get
    with patch.object(animetosho, "MAX_DETAIL_CALLS", ANIMETOSHO_DETAIL_CALLS):
        results = provider.search(QUERIES["animetosho"])
    if not results:
        raise SystemExit("no results, nothing to record")
    return interactions


def _record_supersubtitles() -> list[dict]:
    import urllib.request

    real_urlopen = urllib.request.urlopen
    interactions = []

    def urlopen(request, *args, **kwargs):
        with real_urlopen(request, *args, **kwargs) as response:
            status, body = response.status, response.read()
        interactions.append(_interaction(request.full_url, status, body))
        live = _Response({"status": status, "text": ""})
        live._body = body
        return live

    provider = build_supersubtitles()
    with patch("urllib.request.urlopen", urlopen):
        results = provider.search(QUERIES["supersubtitles"])
        if not results:
            raise SystemExit("no results, nothing to record")
        provider.download(pick_download(results))
    return interactions


def write_fixture(name: str, interactions: list[dict]) -> Path:
    text = json.dumps(
        {"provider": name, "interactions": interactions}, indent=1, ensure_ascii=False
    )
    leaks = find_leaks(text)
    if leaks:
        raise SystemExit("not written, the recording still holds:\n" + "\n".join(leaks))
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_DIR / f"{name}.json"
    path.write_text(text + "\n", encoding="utf-8")
    return path


def record(name: str) -> Path:
    recorder = {"animetosho": _record_animetosho, "supersubtitles": _record_supersubtitles}[name]
    return write_fixture(name, recorder())


if __name__ == "__main__":
    print(record(sys.argv[1]))
