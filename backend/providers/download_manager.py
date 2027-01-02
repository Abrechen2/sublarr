"""Subtitle download orchestration — extracted from ProviderManager.

Contains the three core operations that were previously methods on
ProviderManager so that the class stays under 800 lines.

All functions take explicit arguments rather than ``self`` to keep
them independently testable and re-usable outside of ProviderManager.
"""

import logging
import os
import time

import requests

import decision_log
import provider_reach

# Plan B6 — post-processing pipeline trigger (module-level import so tests can
# patch("providers.download_manager.run_trigger")).
from post_processing.pipeline import run_trigger
from providers import episode_gate
from providers.base import (
    ProviderNotApplicableError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    SubtitleFormat,
    SubtitleResult,
)

logger = logging.getLogger(__name__)

_MAX_SUBTITLE_SIZE = 50 * 1024 * 1024  # 50 MB

# How long a download waits for our own rate limiter to free a slot. Searches
# share the window (opensubtitles: 40 per 10 s), so a burst of them can fill it
# just as the best result is picked; one window length is enough to drain it.
RATE_LIMIT_MAX_WAIT_S = 10.0
_RATE_LIMIT_POLL_S = 0.5


class DownloadRateLimitedError(Exception):
    """Our own rate limiter had no slot for this download within the wait budget.

    Not a provider failure: nothing was sent, so neither the provider's stats
    nor its circuit breaker may count it.
    """


def _stream_download(
    session,
    url: str,
    timeout: int = 15,
    headers: dict | None = None,
    allow_redirects: bool = True,
    provider_name: str | None = None,
    **kwargs,
) -> bytes:
    """Download a subtitle file with a 50 MB size cap (P5).

    Uses streaming to avoid loading the entire response into memory at once.
    Raises RuntimeError if the declared or actual content exceeds _MAX_SUBTITLE_SIZE.
    Extra kwargs (headers, allow_redirects, ...) are forwarded to session.get.

    When ``provider_name`` is supplied, every redirect hop AND the final
    response URL are re-validated against the provider's P1 domain allowlist.
    This closes the "allowlist-valid URL redirects to evil host" bypass.
    """
    get_kwargs = dict(kwargs)
    get_kwargs["stream"] = True
    get_kwargs["timeout"] = timeout
    get_kwargs["allow_redirects"] = allow_redirects
    if headers is not None:
        get_kwargs["headers"] = headers
    with session.get(url, **get_kwargs) as response:
        response.raise_for_status()

        # P1: validate every redirect hop + the final URL against the
        # provider allowlist. Skip when no provider_name is set (back-compat
        # for internal callers that validated upfront and use a keyless
        # download path).
        if provider_name:
            from security_utils import validate_download_url

            hops = [r.url for r in (response.history or [])]
            final_url = response.url
            if final_url:
                hops.append(final_url)
            for hop in hops:
                # Only validate real string URLs — skip MagicMock / non-str
                # objects which appear in unit tests that mock the session.
                if not isinstance(hop, str) or not hop:
                    continue
                hop_ok, hop_err = validate_download_url(hop, provider_name)
                if not hop_ok:
                    raise RuntimeError(
                        f"Subtitle download blocked at redirect hop {hop!r}: {hop_err}"
                    )

        # Preflight: reject oversized files advertised via Content-Length
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                if int(content_length) > _MAX_SUBTITLE_SIZE:
                    raise RuntimeError(
                        f"Subtitle file too large: {int(content_length)} bytes "
                        f"(max {_MAX_SUBTITLE_SIZE})"
                    )
            except ValueError:
                pass  # Non-integer Content-Length — proceed with streaming check

        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=65536):
            total += len(chunk)
            if total > _MAX_SUBTITLE_SIZE:
                raise RuntimeError(
                    f"Subtitle download exceeded size limit of {_MAX_SUBTITLE_SIZE} bytes"
                )
            chunks.append(chunk)

        return b"".join(chunks)


def _stop_requested() -> bool:
    """Whether the scheduled job running on this thread was asked to stop."""
    from services.scheduler.cancellation import abort_requested

    return abort_requested()


def _is_provider_side_failure(exc: BaseException) -> bool:
    """Whether a download failed because of the provider, not because of Sublarr.

    An HTTP error answer (4xx/5xx), a provider rate limit or a timeout says
    the other side refused or could not answer. Anything else — a parser
    error, a KeyError, a disk problem — is ours.
    """
    if isinstance(exc, (ProviderRateLimitError, ProviderTimeoutError, requests.Timeout)):
        return True
    if isinstance(exc, requests.HTTPError):
        return getattr(exc.response, "status_code", None) is not None
    return False


def _wait_for_rate_limit_slot(rate_limit_checker, provider_name: str) -> bool:
    """Ask the limiter until it grants a slot, for at most RATE_LIMIT_MAX_WAIT_S.

    Returns False when the budget runs out or the running job is asked to stop.
    """
    if rate_limit_checker(provider_name):
        return True
    deadline = time.monotonic() + RATE_LIMIT_MAX_WAIT_S
    while not _stop_requested():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(_RATE_LIMIT_POLL_S, remaining))
        if rate_limit_checker(provider_name):
            return True
    return False


def download_subtitle(
    providers: dict,
    circuit_breakers: dict,
    rate_limit_checker,
    result: SubtitleResult,
    raise_skips: bool = False,
) -> bytes | None:
    """Download a subtitle from its provider.

    Args:
        providers: Dict mapping provider name → provider instance.
        circuit_breakers: Dict mapping provider name → CircuitBreaker.
        rate_limit_checker: Callable(provider_name) → bool.
        result: A SubtitleResult from search().
        raise_skips: Raise instead of returning None when the download is
            skipped rather than failed — DownloadRateLimitedError when the
            limiter still has no slot after waiting, ProviderNotApplicableError
            when the provider found the result is not what the query wants.

    Returns:
        Raw subtitle file content, or None on failure.
    """
    provider = providers.get(result.provider_name)
    if not provider:
        logger.error("Provider %s not available for download", result.provider_name)
        return None

    breaker = circuit_breakers.get(result.provider_name)
    if breaker and not breaker.allow_request():
        logger.info("Skipping download from %s: circuit breaker OPEN", result.provider_name)
        provider_reach.note_unavailable(result.provider_name, "circuit_open")
        return None

    if not _wait_for_rate_limit_slot(rate_limit_checker, result.provider_name):
        logger.warning(
            "Download of %s/%s skipped: rate limiter had no free slot within %.0fs",
            result.provider_name,
            result.subtitle_id,
            RATE_LIMIT_MAX_WAIT_S,
        )
        provider_reach.note_unavailable(result.provider_name, "rate_limited")
        if raise_skips:
            raise DownloadRateLimitedError(result.provider_name)
        return None

    try:
        from services.live_activity import downloading

        with downloading(result.provider_name):
            content = provider.download(result)
        result.content = content
        if breaker:
            breaker.record_success()
        return content
    except ProviderNotApplicableError as e:
        # The provider is fine; this result just was not what it looked like
        # (SubDL: a season pack without the requested episode).
        logger.info("Download from %s skipped: %s", result.provider_name, e)
        if raise_skips:
            raise
        return None
    except Exception as e:
        # A provider answering 4xx/5xx, rate-limiting or timing out is the
        # provider's problem and already counted by the breaker below; ERROR
        # is kept for what Sublarr itself got wrong. 49 provider 404s in two
        # days of prod logs were filed as application errors.
        if isinstance(e, ProviderRateLimitError):
            provider_reach.note_unavailable(result.provider_name, "provider_rate_limited")
        level = logging.WARNING if _is_provider_side_failure(e) else logging.ERROR
        logger.log(level, "Download from %s failed: %s", result.provider_name, e)
        if breaker:
            breaker.record_failure()
        return None


class _LengthCheck:
    """Per-search length plausibility gate; the video duration is probed once, lazily."""

    _UNSET = object()

    def __init__(self, query) -> None:
        self._query = query
        self._duration = self._UNSET

    def duration(self) -> float | None:
        """The queried video's length in seconds, probed on first use. Never raises."""
        if self._duration is self._UNSET:
            try:
                import subtitle_plausibility as plausibility

                self._duration = plausibility.video_duration_s(
                    getattr(self._query, "file_path", "") or ""
                )
            except Exception as exc:  # noqa: BLE001 — an unknown length only skips checks
                logger.debug("Video duration probe skipped: %s", exc)
                self._duration = None
        return self._duration

    def reason(self, result: SubtitleResult, content: bytes) -> str | None:
        """Why ``content`` cannot belong to the queried video, or None. Never raises."""
        try:
            import subtitle_plausibility as plausibility

            return plausibility.length_mismatch(
                content,
                self.duration(),
                partial_ok=plausibility.is_partial_subtitle(result, self._query),
            )
        except Exception as exc:  # noqa: BLE001 — a check that cannot run must not block
            logger.debug("Length plausibility check skipped: %s", exc)
            return None


class _TimingCheck:
    """Per-search timing gate; the reference is found once, lazily (see subtitle_timing)."""

    _UNSET = object()

    def __init__(self, query) -> None:
        self._query = query
        self._reference = self._UNSET
        self.review_candidate: SubtitleResult | None = None

    def reference(self, language: str = ""):
        """The timing reference for this search, found on the first call. Never raises.

        ``language`` (the candidate's) only matters on that first call: a search
        asks for one language, so its candidates share it.
        """
        if self._reference is self._UNSET:
            try:
                import subtitle_timing

                self._reference = subtitle_timing.find_reference(
                    getattr(self._query, "file_path", "") or "", language
                )
            except Exception as exc:  # noqa: BLE001 — no reference only skips the check
                logger.debug("Timing reference skipped: %s", exc)
                self._reference = None
        return self._reference

    def judge(self, result: SubtitleResult, content: bytes):
        """(alignment, reference) for ``content``; (None, None) without a verdict."""
        try:
            import subtitle_timing
            from subtitle_dialogue import dialogue_starts

            reference = self.reference(getattr(result, "language", "") or "")
            if reference is None:
                return None, None
            starts = dialogue_starts(content)
            if not starts:
                return None, None
            return subtitle_timing.align(reference.starts, starts), reference
        except Exception as exc:  # noqa: BLE001 — a check that cannot run must not block
            logger.debug("Timing check skipped: %s", exc)
            return None, None


def search_and_download_best(
    search_fn,
    download_fn,
    update_stats_fn,
    query,
    format_filter: SubtitleFormat | None = None,
    min_score: int = 0,
    must_contain: list[str] | None = None,
    must_not_contain: list[str] | None = None,
    preferred_format: SubtitleFormat | None = None,
) -> SubtitleResult | None:
    """Search providers, pick the best result, and download it.

    Args:
        search_fn: Callable that accepts (query, format_filter, must_contain,
                   must_not_contain) and returns [SubtitleResult].
        download_fn: Callable that accepts (result) and returns bytes | None.
        update_stats_fn: Callable that accepts (provider_name, success, score).
        query: VideoQuery to search for.
        format_filter: Optional format constraint.
        min_score: Lowest final score a downloaded result may have.
        must_contain: Release title must contain all of these strings.
        must_not_contain: Release title must not contain any of these strings.

    Returns:
        SubtitleResult with content populated, or None.
    """
    results = search_fn(
        query,
        format_filter=format_filter,
        must_contain=must_contain,
        must_not_contain=must_not_contain,
    )
    if min_score > 0:
        # Here and not in the search: its cache is shared by callers with other
        # floors, and it filters before the release-group bonus is added.
        good = [r for r in results if r.score >= min_score]
        if len(good) < len(results):
            logger.info("%d result(s) below score %d left out", len(results) - len(good), min_score)
        results = good
    if not results:
        return None

    if preferred_format is not None:
        # Keep provider scoring order within each group. Only issue one search.
        results = sorted(results, key=lambda candidate: candidate.format != preferred_format)

    rate_limited_providers: set[str] = set()
    length_check = _LengthCheck(query)
    timing_check = _TimingCheck(query)
    # The first candidate an untrusted reference refused: if every candidate
    # is refused, the reference (a sidecar) is the likelier fault.
    timing_fallback: SubtitleResult | None = None
    for result in results:
        if result.provider_name in rate_limited_providers:
            decision_log.download_attempt(result.provider_name, result.subtitle_id, "rate_limited")
            continue
        listed_filename = result.filename
        try:
            content = download_fn(result)
            if content is not None:
                # Plan B3 — granular blacklist by content hash. The (provider,
                # subtitle_id) filter runs pre-download in _finalise_search_results,
                # but the same provider can serve byte-identical content under
                # rotating IDs. Recompute SHA-256 here so a blacklisted hash is
                # honoured even when the ID changes between sessions. Without
                # this, the entire `file_hash` column on `blacklist_entries` is
                # unreachable at runtime (caught by the 2026-04-30 audit).
                if _is_content_hash_blacklisted(result.provider_name, content):
                    logger.info(
                        "Skipping %s/%s: content hash is blacklisted",
                        result.provider_name,
                        result.subtitle_id,
                    )
                    decision_log.download_attempt(
                        result.provider_name, result.subtitle_id, "hash_blacklisted"
                    )
                    continue
                if result.filename != listed_filename:
                    wrong_member = episode_gate.archive_member_reason(
                        result, result.filename, query
                    )
                    if wrong_member:
                        # The listing named this episode, the archive held another.
                        logger.info(
                            "Skipping %s/%s: %s",
                            result.provider_name,
                            result.subtitle_id,
                            wrong_member,
                        )
                        decision_log.download_attempt(
                            result.provider_name,
                            result.subtitle_id,
                            "episode_mismatch",
                            detail=wrong_member,
                        )
                        continue
                mismatch = length_check.reason(result, content)
                if mismatch:
                    # Downloaded fine, but for another cut or episode (prod
                    # 2026-10: BD double-length ep 1 on a 24-min file). Not a
                    # provider failure; the next candidate may well fit.
                    logger.info(
                        "Skipping %s/%s: length does not fit the video: %s",
                        result.provider_name,
                        result.subtitle_id,
                        mismatch,
                    )
                    decision_log.download_attempt(
                        result.provider_name, result.subtitle_id, "length_mismatch", detail=mismatch
                    )
                    continue
                from forced_detection import content_kind_mismatch

                wrong_kind = content_kind_mismatch(
                    result, content, query, duration_s=length_check.duration()
                )
                if wrong_kind:
                    # Not the kind this item waits for (a "signs" file that is
                    # full dialogue, an unlabeled signs track for a full item).
                    logger.info(
                        "Skipping %s/%s: %s", result.provider_name, result.subtitle_id, wrong_kind
                    )
                    decision_log.download_attempt(
                        result.provider_name, result.subtitle_id, "kind_mismatch", detail=wrong_kind
                    )
                    continue
                if not _passes_timing(result, content, timing_check):
                    if timing_fallback is None and not timing_check.reference().trusted:
                        timing_fallback = result
                    continue
                return _select(result, update_stats_fn)
            else:
                update_stats_fn(result.provider_name, success=False, score=0)
                decision_log.download_attempt(
                    result.provider_name, result.subtitle_id, "download_failed"
                )
        except ProviderNotApplicableError as e:
            decision_log.download_attempt(
                result.provider_name, result.subtitle_id, "not_applicable", detail=str(e)
            )
        except DownloadRateLimitedError:
            # Our own limiter, not the provider: no stats failure, and the
            # provider's remaining results would only wait out the same window.
            rate_limited_providers.add(result.provider_name)
            decision_log.download_attempt(result.provider_name, result.subtitle_id, "rate_limited")
        except Exception as e:
            logger.warning("Download failed for %s: %s", result.subtitle_id, e)
            update_stats_fn(result.provider_name, success=False, score=0)
            decision_log.download_attempt(
                result.provider_name, result.subtitle_id, "error", detail=str(e)
            )

    if timing_check.review_candidate is not None:
        return _select(timing_check.review_candidate, update_stats_fn)
    if timing_fallback is not None:
        logger.warning(
            "Every candidate disagreed with the timing reference (%s); taking %s/%s",
            timing_check.reference().source,
            timing_fallback.provider_name,
            timing_fallback.subtitle_id,
        )
        return _select(timing_fallback, update_stats_fn)
    return None


def _passes_timing(result: SubtitleResult, content: bytes, timing_check: _TimingCheck) -> bool:
    """Keep, shift into place, or refuse ``content`` by its timing. Never raises.

    Only with automatic repair enabled; otherwise every candidate passes.
    """
    import subtitle_timing
    from services import auto_repair

    if not auto_repair.auto_repair_enabled():
        return True
    alignment, reference = timing_check.judge(result, content)
    if alignment is None:
        return True
    review = alignment.review_kind
    if alignment.verdict == subtitle_timing.SHIFT:
        shifted = (
            subtitle_timing.shift_content(content, alignment.offset_s)
            if reference.trusted
            else None
        )
        if shifted is None:
            review = "offset"
        else:
            logger.info(
                "Shifting %s/%s by %.1f s to match %s",
                result.provider_name,
                result.subtitle_id,
                -alignment.offset_s,
                reference.source,
            )
            result.content = shifted
            decision_log.download_attempt(
                result.provider_name,
                result.subtitle_id,
                "timing_shifted",
                detail=f"{-alignment.offset_s:+.1f} s",
            )
    if review:
        # Prefer an already aligned release. If none exists, retain the
        # first plausible download without changing or blacklisting it.
        if timing_check.review_candidate is None:
            timing_check.review_candidate = result
        decision_log.download_attempt(
            result.provider_name, result.subtitle_id, "timing_review", detail=review
        )
        return False
    if alignment.verdict == subtitle_timing.MISMATCH:
        detail = f"{alignment.match:.0%} of lines start with {reference.source}"
        logger.info(
            "Skipping %s/%s: timing does not fit the video: %s",
            result.provider_name,
            result.subtitle_id,
            detail,
        )
        decision_log.download_attempt(
            result.provider_name, result.subtitle_id, "timing_mismatch", detail=detail
        )
        return False
    return True


def _select(result: SubtitleResult, update_stats_fn) -> SubtitleResult:
    """Record ``result`` as the chosen download and return it."""
    update_stats_fn(result.provider_name, success=True, score=result.score)
    try:
        from providers.reranker import apply_auto_reranking

        apply_auto_reranking()
    except Exception as _rr_err:
        logger.debug("Re-ranking trigger skipped: %s", _rr_err)
    decision_log.download_attempt(result.provider_name, result.subtitle_id, "selected")
    decision_log.selected(result)
    return result


def _is_content_hash_blacklisted(provider_name: str, content: bytes) -> bool:
    """Return True if SHA-256(content) is on the blacklist for this provider.

    Failures are swallowed (logged at DEBUG): the blacklist table or the DB
    session may be unavailable in unit tests / startup paths, and a check
    failure must never block an otherwise-valid download.
    """
    try:
        import hashlib

        from db.blacklist import is_blacklisted_by_hash

        content_hash = hashlib.sha256(content).hexdigest()
        return bool(is_blacklisted_by_hash(provider_name, content_hash))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Hash blacklist check skipped for %s: %s", provider_name, exc)
        return False


_VIDEO_EXTS_FOR_SIDECAR = (".mkv", ".mp4", ".m4v", ".webm", ".mov", ".avi", ".ts")


def _video_for_sidecar(sidecar_path: str) -> str | None:
    """Resolve a single video, stripping only recognised subtitle suffixes.

    Never walk up arbitrary dotted names (e.g. Show.S01E02 -> Show).
    Ambiguous companions are unsafe for foreign-track removal and sync.
    """
    from subtitle_filename import parse_sidecar_of, parse_subtitle_filename

    parsed = parse_subtitle_filename(sidecar_path)
    stem = os.path.splitext(sidecar_path)[0]
    stems = {stem}
    if parsed:
        stems.add(os.path.join(os.path.dirname(sidecar_path), parsed.base))
    folder = os.path.dirname(sidecar_path)
    names = {os.path.basename(base) for base in stems}
    hits = []
    # Videos whose own name ends in a language code (Film.It.mkv + Film.It.hi.srt).
    # The plain reading of the name wins when it finds a video.
    by_stem = []
    try:
        with os.scandir(folder or ".") as entries:
            for entry in entries:
                name, ext = os.path.splitext(entry.name)
                if ext.lower() not in _VIDEO_EXTS_FOR_SIDECAR:
                    continue
                if name in names:
                    matches = hits
                elif parse_sidecar_of(sidecar_path, name):
                    matches = by_stem
                else:
                    continue
                # A library of symlinked videos is supported: follow the link.
                if os.path.isfile(entry.path):
                    matches.append(os.path.join(folder, entry.name))
    except OSError as exc:
        logger.debug("Cannot check companion videos for %s: %s", sidecar_path, exc)
        return None
    found = hits or by_stem
    return found[0] if len(found) == 1 else None


def _is_same_media_file(existing_path: str, attempted_path: str) -> bool:
    """True when two sidecar paths describe subtitles for the same video.

    Dedup-on-download exists to stop us writing a subtitle we already hold for
    *this* episode — a re-download, or an upgrade that scored the same file
    again. Until 1.14.2 the only identity test was "same directory", which a
    season folder satisfies for every episode in it. A subtitle fetched for
    S01E04 that happened to be byte-identical to the sidecar next to S01E02
    was therefore reported as a duplicate of it, and the caller treats a
    duplicate as a successful download: it deletes the wanted item and returns
    the other episode's path. The record that S01E04 was still missing a
    subtitle disappeared, silently.

    Identity is the media base — ``Show.S01E04`` out of
    ``Show.S01E04.de.srt`` — so the same episode in a different language or
    format still compares equal on base and is caught by the caller's own
    checks, while a different episode never is.

    Returns False when either name cannot be parsed. That direction is
    deliberate: a redundant write costs a file, a false duplicate costs the
    knowledge that something is missing.
    """
    from subtitle_filename import parse_subtitle_filename

    existing = parse_subtitle_filename(existing_path)
    attempted = parse_subtitle_filename(attempted_path)
    if existing is None or attempted is None:
        return False
    return existing.base == attempted.base


def save_subtitle(
    result: SubtitleResult,
    output_path: str,
    series_id: int | None = None,
    movie_id: int | None = None,
    instance_name: str | None = None,
) -> str:
    """Save a downloaded subtitle to disk.

    .. important::
        The returned path **must** be used by the caller for any further
        operations (auto-sync, NFO writing, recording the saved location).
        ``output_path`` is treated as a *hint*: when the actual subtitle
        format does not match the input extension (e.g. caller asked for
        ``.de.ass`` but content detection determined SRT) this function
        rewrites the extension, writes the file under the corrected name,
        and returns the corrected path. Discarding the return value leaves
        the caller pointing at a file that does not exist on disk.

        See ``wanted_search/process.py`` for the canonical usage pattern
        (``saved_path = manager.save_subtitle(...)``).

    Args:
        result: SubtitleResult with content populated.
        output_path: Suggested path. The extension is treated as a hint
            and may be rewritten to match the actual subtitle format.
        series_id: Series owner key for per-series pipeline overrides — the
            Sonarr series ID, or the negated id of a standalone series
            (``services.media_ids.series_key_for_item``).
        movie_id: Movie owner key (Radarr movie ID, or the negated id of a
            standalone movie). Used only to enqueue the foreign-track
            cleanup with the movie's id (so the drain resolves the movie's
            language profile and track-policy override); the post-processing
            pipeline itself has no per-movie overrides. Pass when the wanted
            item is a movie (series_id stays None).
        instance_name: The Sonarr/Radarr instance the ids belong to (the wanted
            item's ``instance_name``); None is the default instance. Ids are only
            unique per instance (Forgejo #69).

    Returns:
        Actual path the subtitle was saved to (may differ from ``output_path``
        when the extension was rewritten).

    Raises:
        ValueError: If result has no content or path is outside media_path.
        RuntimeError: If disk space is insufficient or I/O fails.
    """
    from providers.format_validator import _validate_subtitle_content, detect_format_from_content

    if not result.content:
        raise ValueError("SubtitleResult has no content (download first)")

    # The P4 check counts NULs and format detection looks for ASCII markers, so
    # UTF-16/32 (half NULs) would be rejected as binary. Only those are converted
    # up front; legacy codepages are checked as they came and converted by the
    # sanitizer, so a binary signature is still seen as one.
    from subtitle_encoding import ensure_utf8, is_wide_unicode

    if is_wide_unicode(result.content):
        result.content = ensure_utf8(result.content, language=result.language)

    # Validate content against declared format before processing (P4)
    fmt_hint = result.format.value if result.format != SubtitleFormat.UNKNOWN else "srt"
    valid, reason = _validate_subtitle_content(result.content, fmt_hint)
    if not valid:
        raise RuntimeError(f"Downloaded subtitle content failed validation: {reason}")

    # Determine extension — detect from content if format is unknown
    if result.format == SubtitleFormat.UNKNOWN and result.content:
        result.format = detect_format_from_content(result.content)
    ext = result.format.value if result.format != SubtitleFormat.UNKNOWN else "srt"
    if not output_path.lower().endswith(f".{ext}"):
        # Telemetry: callers that ignore the return value will end up referring
        # to a path that does not exist on disk. This warning lets us spot the
        # frequency in production logs and identify any remaining bad callers.
        original = output_path
        base, _ = os.path.splitext(output_path)
        output_path = f"{base}.{ext}"
        logger.warning(
            "save_subtitle: rewrote extension %r → %r "
            "(provider=%s, declared format=%s, actual ext=%s); "
            "callers MUST use the returned path",
            original,
            output_path,
            result.provider_name,
            result.format.value,
            ext,
        )

    # Check disk space before writing (defensive guard)
    try:
        import shutil

        stat = shutil.disk_usage(os.path.dirname(output_path))
        free_mb = stat.free / (1024 * 1024)
        MIN_FREE_SPACE_MB = 100
        if free_mb < MIN_FREE_SPACE_MB:
            raise RuntimeError(
                f"Insufficient disk space: {free_mb:.0f}MB free, "
                f"need at least {MIN_FREE_SPACE_MB}MB"
            )
    except OSError as e:
        logger.warning("Failed to check disk space for %s: %s", output_path, e)

    # Validate output path is within allowed media directory (path traversal guard)
    try:
        import security_utils as _security_utils
        from config import get_settings as _get_settings

        _settings = _get_settings()
        _media_path = getattr(_settings, "media_path", "/media")
        # Resolve is_safe_path from the source module at call time so
        # monkeypatch("security_utils.is_safe_path") (legacy + B6 tests) works.
        if not _security_utils.is_safe_path(output_path, _media_path):
            raise ValueError(f"save_subtitle: output_path {output_path!r} is outside media_path")
    except ValueError:
        raise
    except Exception as e:
        logger.debug("Path validation skipped (config unavailable, likely in tests): %s", e)

    # Sanitise + the B5 repair pass (BOM, newlines, invalid decimals, overlapping
    # cues, encoding mis-detection) before the content is written and hashed.
    #
    # This lives in subtitle_normalise so the repair feature can reproduce it
    # exactly: the hash recorded below is of the NORMALISED content, so a
    # re-download has to be put through the same transform before it can be
    # compared against it. Duplicating the chain here is how they drifted apart
    # in the first place.
    from subtitle_normalise import normalise_downloaded_content

    result.content = normalise_downloaded_content(
        result.content, result.format, language=result.language
    )

    # The provider's language label is a claim; the letters are the evidence.
    # Prod 2026-09-06: OpenSubtitles delivered "German" (score 4) that was
    # Traditional Chinese, and it went to disk as ``.de.srt``. RuntimeError is
    # the class every download step already treats as "this candidate failed".
    from subtitle_script import script_mismatch

    wrong_script = script_mismatch(result.content.decode("utf-8", "ignore"), result.language)
    if not wrong_script:
        # Same letters, other language: Indonesian, Vietnamese or Catalan as
        # "English", English as "German" (prod 2026-11-08: 131 such files).
        from subtitle_language import language_mismatch

        wrong_script = language_mismatch(result.content, result.language)
    if wrong_script:
        raise RuntimeError(
            f"Downloaded subtitle rejected — {wrong_script} "
            f"(provider={result.provider_name}, id={result.subtitle_id})"
        )

    # Duplicate detection: skip write if identical content already exists on disk
    suspect_duplicate = None
    try:
        from config import get_settings as _get_settings_dedup
        from db.repositories.cleanup import CleanupRepository
        from dedup_engine import compute_content_hash_from_bytes
        from error_handler import DuplicateSubtitleError

        _dedup_settings = _get_settings_dedup()
        if getattr(_dedup_settings, "dedup_on_download", True):
            content_hash = compute_content_hash_from_bytes(result.content)
            _output_dir = os.path.dirname(os.path.abspath(output_path))

            repo = CleanupRepository()
            matches = repo.find_by_content_hash(content_hash)
            stale_paths = []
            duplicate_path = None

            for match in matches:
                match_path = match["file_path"]
                if not os.path.isfile(match_path):
                    stale_paths.append(match_path)
                    continue
                if os.path.dirname(os.path.abspath(match_path)) != _output_dir:
                    continue
                if not _is_same_media_file(match_path, output_path):
                    continue
                duplicate_path = match_path
                break

            if stale_paths:
                repo.delete_hashes_by_paths(stale_paths)
                logger.debug("Cleaned %d stale hash entries", len(stale_paths))

            from services.suspect_sidecars import is_suspect_sidecar

            if duplicate_path and is_suspect_sidecar(duplicate_path):
                # The very bytes quarantined as another episode's subtitle,
                # from another provider. Not a duplicate of a good subtitle:
                # the caller would drop the wanted item as served.
                suspect_duplicate = duplicate_path
            elif duplicate_path:
                logger.info(
                    "Duplicate subtitle skipped: hash %s already at %s",
                    content_hash[:12],
                    duplicate_path,
                )
                raise DuplicateSubtitleError(content_hash, duplicate_path, output_path)
    except DuplicateSubtitleError:
        raise
    except Exception as e:
        logger.debug("Dedup check skipped: %s", e)
    from services.suspect_sidecars import is_quarantined_content

    if not suspect_duplicate and is_quarantined_content(output_path, result.content):
        # The quarantined file is in the trash, so the check above has nothing
        # on disk to match; these are still its bytes.
        suspect_duplicate = output_path
    if suspect_duplicate:
        raise RuntimeError(
            "Downloaded subtitle rejected — identical to "
            f"{os.path.basename(suspect_duplicate)}, quarantined as another episode's "
            f"subtitle (provider={result.provider_name}, id={result.subtitle_id})"
        )

    # No write path may trade a subtitle for a signs track: Horimiya S01E04/E07
    # lost 387 lines to a 40-line AnimeTosho track (prod 2026-10).
    from services.suspect_sidecars import dialogue_loss_against_existing

    dialogue_loss = dialogue_loss_against_existing(
        output_path, result.language or "", result.content
    )
    if dialogue_loss:
        raise RuntimeError(
            f"Downloaded subtitle rejected — {dialogue_loss} "
            f"(provider={result.provider_name}, id={result.subtitle_id})"
        )

    # Create directory with error handling
    try:
        dir_path = os.path.dirname(output_path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)
    except OSError as e:
        logger.error("Failed to create directory for %s: %s", output_path, e)
        raise RuntimeError(f"Cannot create directory for subtitle: {e}") from e

    # Never publish over an unbacked file, including one created while
    # the download was being written to a temporary file.
    from services.subtitle_restore import replace_sidecar

    try:
        replace_sidecar(output_path, result.content)
    except OSError as e:
        logger.error("Failed to write subtitle to %s: %s", output_path, e)
        raise RuntimeError(f"Cannot write subtitle file: {e}") from e

    # A sidecar quarantined as another episode's subtitle was kept until now;
    # this one replaces it (same name: already overwritten above).
    from services.suspect_sidecars import retire_sparse_siblings, retire_suspect_siblings

    retire_suspect_siblings(output_path, result.language or "")
    retire_sparse_siblings(output_path, result.language or "")

    # Register hash in dedup DB after successful write
    try:
        from db.repositories.cleanup import CleanupRepository as CleanupRepo
        from dedup_engine import compute_content_hash_from_bytes as _chfb

        _hash = _chfb(result.content)
        _ext = result.format.value if result.format.value != "unknown" else "srt"
        CleanupRepo().upsert_hash(
            file_path=output_path,
            content_hash=_hash,
            file_size=len(result.content),
            format=_ext,
            language=result.language,
        )
    except Exception as e:
        try:
            from extensions import db as _db

            _db.session.rollback()
        except Exception:
            logger.debug(
                "Could not roll back the DB session after a failed hash registration", exc_info=True
            )
        logger.debug("Failed to register subtitle hash after write: %s", e)

    logger.info(
        "Saved subtitle: %s (%s, %s, score=%d)",
        output_path,
        result.provider_name,
        result.language,
        result.score,
    )

    # Fire subtitle_downloaded event for post-processing hooks
    try:
        from events import emit_event

        emit_event(
            "subtitle_downloaded",
            {
                "subtitle_path": output_path,
                "provider_name": result.provider_name or "",
                "language": result.language or "",
                "format": result.format.value if result.format else "",
                "score": result.score or 0,
            },
        )
    except Exception as _ev_err:
        logger.debug("subtitle_downloaded event skipped: %s", _ev_err)

    # Post-download processing pipeline
    try:
        from services.processing_pipeline import _run_pipeline_for_path

        _run_pipeline_for_path(output_path, series_id=series_id, instance_name=instance_name)
    except Exception as _exc:
        logger.warning("[pipeline] hook error: %s", _exc)

    # Remember the exact normalized input *and* the exact processed file.
    # A later quarantine must reject the input from other providers too.
    try:
        from services.suspect_sidecars import record_processed_download

        record_processed_download(output_path, result.content)
    except Exception:
        logger.warning("Could not record processed subtitle provenance", exc_info=True)

    # Foreign-track cleanup hook (additive, best-effort). Strips embedded
    # non-target subtitle tracks from the video container now that a
    # target-language sidecar has landed — closing the gap where
    # provider-downloaded episodes never went through the extract path.
    # No-ops unless cleanup_foreign_tracks_default (or a series override)
    # is enabled; the keep-set is target ∪ configured always-keep
    # languages. Errors are swallowed inside the hook.
    #
    # Queued, not run here: the remux waits for the media I/O slot, and a
    # scheduled search saving a subtitle sat up to 3600 s behind ffsubsync
    # (prod 2026-09-24/25, searches booked timeout). The automation drain
    # owns long media work.
    _video = None
    try:
        from services.foreign_track_cleanup import foreign_track_cleanup_decision

        _video = _video_for_sidecar(output_path)
        _ftc_item = {
            "sonarr_series_id": series_id,
            "radarr_movie_id": movie_id,
            "instance_name": instance_name,
        }
        # Unknown (switch unreadable right now) still queues: the drain
        # re-reads the switch before it touches the file and retries while it
        # stays unreadable. Dropping it here would lose the cleanup for good.
        if _video and foreign_track_cleanup_decision(_ftc_item) is not False:
            from db.models.core import SubtitleAutomationQueueEntry
            from db.repositories.subtitle_automation_queue import (
                SubtitleAutomationQueueRepository,
            )

            SubtitleAutomationQueueRepository().enqueue(
                wanted_item_id=int(series_id or 0),
                file_path=_video,
                target_language=str(result.language or "").lower()[:8],
                task_type=SubtitleAutomationQueueEntry.TASK_FOREIGN_TRACK_CLEANUP,
                radarr_movie_id=movie_id,
                instance_name=instance_name,
            )
    except Exception as _exc:
        # The enqueue commits; a failed one (two workers inserting the same
        # key) leaves the session unusable for the caller's next write.
        try:
            from extensions import db as _db

            _db.session.rollback()
        except Exception:  # noqa: BLE001 — nothing more to salvage here
            pass
        logger.warning("[foreign-track] post-download cleanup not queued: %s", _exc)

    # Media-server refresh (best-effort) — a new sidecar landed, so tell the
    # configured media servers to re-scan the item. A later container strip
    # sends its own refresh from the automation drain. No-op when no server
    # is configured.
    try:
        from services.media_server_notify import notify_media_servers

        notify_media_servers(_video or output_path, "episode" if series_id else "")
    except Exception as _exc:
        logger.debug("[mediaserver] post-download refresh skipped: %s", _exc)

    # Post-download shell command (user-configurable, Bazarr parity)
    from post_download import run_post_download_command

    try:
        from config import get_settings as _pd_get_settings

        _pd_settings = _pd_get_settings()
        _pd_cmd = getattr(_pd_settings, "post_download_command", "")
    except Exception:
        _pd_cmd = ""

    if _pd_cmd:
        try:
            _pd_enabled = getattr(_pd_settings, "post_processing_enabled", False)
            _pd_media_type = "series" if series_id is not None else "movie"
            run_post_download_command(
                _pd_cmd,
                subtitle_path=output_path,
                language=result.language or "",
                provider=result.provider_name or "",
                score=result.score or 0,
                media_type=_pd_media_type,
                enabled=_pd_enabled,
            )
        except Exception as _pd_err:
            logger.warning("post_download_command hook failed: %s", _pd_err)

    # Plan B6 — fire after_download post-processing trigger.
    # The pipeline runs on a dedicated thread pool so this returns immediately;
    # an empty op list is a no-op in run_trigger itself.
    try:
        from post_processing.config_store import get_trigger_ops

        op_ids = get_trigger_ops("after_download")
        if op_ids:
            run_trigger(
                trigger="after_download",
                op_ids=op_ids,
                context={
                    "subtitle_path": output_path,
                    "video_path": "",
                    "lang": result.language or "",
                    "score": result.score or 0,
                    "trigger": "after_download",
                },
            )
    except Exception as _pp_err:
        logger.warning("post_processing after_download skipped: %s", _pp_err)

    return output_path
