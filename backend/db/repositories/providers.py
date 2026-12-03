"""Provider cache, download history, and statistics repository using SQLAlchemy ORM.

Replaces the raw sqlite3 queries in db/providers.py with SQLAlchemy ORM operations.
Return types match the existing functions exactly.

CRITICAL: The weighted running average for avg_response_time_ms MUST match the
existing formula: (old_avg * (total_searches - 1) + new_time) / total_searches.
"""

import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select

from db.models.providers import ProviderCache, ProviderStats, SubtitleDownload
from db.repositories.base import BaseRepository

logger = logging.getLogger(__name__)


class ProviderRepository(BaseRepository):
    """Repository for provider_cache, subtitle_downloads, and provider_stats tables."""

    # ---- Provider Cache ----------------------------------------------------------

    def cache_provider_results(
        self,
        provider_name: str,
        query_hash: str,
        results_json: str,
        ttl_hours: int = 6,
        format_filter: str = None,
    ):
        """Cache provider search results with TTL expiry.

        Updates existing entry for (provider_name, query_hash) instead of
        inserting a duplicate (M3 fix).
        """
        now = datetime.now(UTC)
        expires = now + timedelta(hours=ttl_hours)

        existing = self.session.execute(
            select(ProviderCache)
            .where(
                ProviderCache.provider_name == provider_name,
                ProviderCache.query_hash == query_hash,
            )
            .limit(1)
        ).scalar_one_or_none()

        if existing:
            existing.results_json = results_json
            existing.cached_at = now
            existing.expires_at = expires
        else:
            entry = ProviderCache(
                provider_name=provider_name,
                query_hash=query_hash,
                results_json=results_json,
                cached_at=now,
                expires_at=expires,
            )
            self.session.add(entry)
        self._commit()

    def get_cached_results(
        self, provider_name: str, query_hash: str, format_filter: str = None
    ) -> str | None:
        """Get cached provider results if not expired.

        Returns:
            Cached results JSON string or None.
        """
        now = datetime.now(UTC)
        stmt = (
            select(ProviderCache.results_json)
            .where(
                ProviderCache.provider_name == provider_name,
                ProviderCache.query_hash == query_hash,
                ProviderCache.expires_at > now,
            )
            .order_by(ProviderCache.cached_at.desc())
            .limit(1)
        )
        result = self.session.execute(stmt).scalar()
        return result

    def cleanup_expired_cache(self):
        """Remove expired cache entries."""
        now = datetime.now(UTC)
        self.session.execute(delete(ProviderCache).where(ProviderCache.expires_at < now))
        self._commit()

    def get_provider_cache_stats(self) -> dict:
        """Get aggregated cache stats per provider (total entries, active/expired)."""
        now = datetime.now(UTC)
        # Counted in Python rather than with a SQL GROUP BY: the aggregate form
        # needs a boolean-to-integer cast that SQLite and Postgres spell
        # differently, and the row count here is small enough that the manual
        # pass is not worth a dialect branch.
        all_entries = self.session.execute(
            select(ProviderCache.provider_name, ProviderCache.expires_at)
        ).all()

        stats = {}
        for name, expires_at in all_entries:
            if name not in stats:
                stats[name] = {"total": 0, "active": 0}
            stats[name]["total"] += 1
            if expires_at is None:
                continue
            # SQLite returns naive datetimes (no tz), while `now` is tz-aware;
            # comparing the two raises "can't compare offset-naive and
            # offset-aware datetimes" and 500s GET /api/v1/providers/stats on
            # SQLite installs. Normalise naive values to UTC before comparing.
            exp = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=UTC)
            if exp > now:
                stats[name]["active"] += 1
        return stats

    def clear_provider_cache(self, provider_name: str = None):
        """Clear provider cache. If provider_name is given, only clear that provider."""
        if provider_name:
            self.session.execute(
                delete(ProviderCache).where(ProviderCache.provider_name == provider_name)
            )
        else:
            self.session.execute(delete(ProviderCache))
        self._commit()

    # ---- Subtitle Download History -----------------------------------------------

    def record_subtitle_download(
        self,
        provider_name: str,
        subtitle_id: str,
        language: str,
        fmt: str,
        file_path: str,
        score: int,
        source: str = "provider",
        upgraded_from_id: int | None = None,
        score_breakdown: dict | None = None,
        decision_log_json: str | None = None,
        subtitle_type: str = "full",
    ) -> int | None:
        """Record a subtitle download for history tracking. Returns the row id.

        Args:
            provider_name: Name of the provider (use "whisper" for Whisper-generated subs).
            subtitle_id: Provider-assigned subtitle ID (or job_id for Whisper).
            language: Target language code.
            fmt: Subtitle format ("srt", "ass", etc.).
            file_path: Absolute path to the saved subtitle file.
            score: Provider score (0 for Whisper-generated).
            source: Source type -- "provider" (default), "whisper", or "manual".
            upgraded_from_id: DB id of the previous SubtitleDownload this one replaces.
            score_breakdown: Per-component score points dict, stored as JSON so
                History can explain why this subtitle won.
            decision_log_json: JSON snapshot of the selection decision log, or None.
            subtitle_type: "full" (default) or the sidecar modifier ("forced", ...).
        """
        import json

        now = self._now()
        breakdown_json = None
        if score_breakdown:
            try:
                breakdown_json = json.dumps(score_breakdown)
            except (TypeError, ValueError):
                breakdown_json = None
        entry = SubtitleDownload(
            provider_name=provider_name,
            subtitle_id=subtitle_id,
            language=language,
            format=fmt,
            file_path=file_path,
            score=score,
            score_breakdown=breakdown_json,
            source=source,
            downloaded_at=now,
            upgraded_from_id=upgraded_from_id,
            decision_log_json=decision_log_json,
            subtitle_type=subtitle_type or "full",
        )
        self.session.add(entry)
        self._commit()
        return entry.id

    def get_decision_log(self, download_id: int) -> str | None:
        """Return the raw decision-log JSON for a download row, or None."""
        entry = self.session.get(SubtitleDownload, download_id)
        if not entry:
            return None
        return entry.decision_log_json

    @staticmethod
    def _is_type(subtitle_type: str):
        """Filter for one subtitle type; rows from before the column count as full."""
        if subtitle_type == "full":
            return or_(
                SubtitleDownload.subtitle_type == "full", SubtitleDownload.subtitle_type.is_(None)
            )
        return SubtitleDownload.subtitle_type == subtitle_type

    def _current_machine_translations(self, video_paths: list[str]) -> list[tuple[str, str, str]]:
        """``(video, language, format)`` whose LATEST download row is a machine translation.

        Provenance is the most recent record for a sidecar, not any record: a
        genuine subtitle saved over a machine translation (same language and
        format, so the same file) must count as genuine again — as a
        translation source and when deciding what to retire or repair.

        Only full-subtitle rows count: a forced/HI sidecar is a different file
        with its own history, and a genuine one saved later must not make the
        machine-translated main subtitle look genuine (#51).
        """
        latest: dict[tuple[str, str, str], str] = {}
        for start in range(0, len(video_paths), 500):
            chunk = video_paths[start : start + 500]
            stmt = (
                select(
                    SubtitleDownload.file_path,
                    SubtitleDownload.language,
                    SubtitleDownload.format,
                    SubtitleDownload.source,
                )
                .where(SubtitleDownload.file_path.in_(chunk), self._is_type("full"))
                .order_by(SubtitleDownload.downloaded_at.desc(), SubtitleDownload.id.desc())
            )
            for path, lang, fmt, source in self.session.execute(stmt).all():
                if path and lang and fmt:
                    latest.setdefault((path, lang, fmt), source or "")
        return sorted(key for key, source in latest.items() if source == "machine_translation")

    def list_machine_translations(self) -> list[tuple[str, str, str]]:
        """``(video path, language, format)`` of every current machine translation."""
        paths = self.session.execute(
            select(SubtitleDownload.file_path)
            .where(SubtitleDownload.source == "machine_translation")
            .distinct()
        ).scalars()
        return self._current_machine_translations([p for p in paths if p])

    def delete_machine_translation_records(self, video_path: str, language: str, fmt: str) -> int:
        """Forget the machine-translation rows for one sidecar; return how many went."""
        result = self.session.execute(
            delete(SubtitleDownload).where(
                SubtitleDownload.file_path == video_path,
                SubtitleDownload.language == language,
                SubtitleDownload.format == fmt,
                SubtitleDownload.source == "machine_translation",
            )
        )
        self._commit_now()
        return result.rowcount or 0

    def get_machine_translation_sidecars(self, video_path: str) -> list[tuple[str, str]]:
        """``(language, format)`` of every current machine translation for this video."""
        return [
            (lang, fmt) for _path, lang, fmt in self._current_machine_translations([video_path])
        ]

    def get_machine_translation_formats(self, video_path: str, language: str) -> list[str]:
        """Formats of the current machine translations for this video and language.

        MT rows are keyed by the VIDEO path (``record_mt_output``), so the
        sidecar itself is ``<video base>.<language>.<format>``.
        """
        return sorted(
            fmt
            for _path, lang, fmt in self._current_machine_translations([video_path])
            if lang == language
        )

    def get_latest_download_id(self, file_path: str, language: str | None = None) -> int | None:
        """Return the id of the most recent SubtitleDownload for this file, or None.

        ``file_path`` is the video, shared by every language: pass ``language``
        so an upgrade is not chained to another language's download.
        """
        from sqlalchemy import desc, select

        stmt = select(SubtitleDownload.id).where(SubtitleDownload.file_path == file_path)
        if language:
            stmt = stmt.where(SubtitleDownload.language == language)
        stmt = stmt.order_by(desc(SubtitleDownload.downloaded_at)).limit(1)
        return self.session.execute(stmt).scalar_one_or_none()

    def get_provider_download_stats(self) -> dict:
        """Get download counts per provider, broken down by format."""
        stmt = select(
            SubtitleDownload.provider_name,
            SubtitleDownload.format,
            func.count(),
        ).group_by(SubtitleDownload.provider_name, SubtitleDownload.format)
        rows = self.session.execute(stmt).all()

        stats = {}
        for name, fmt, count in rows:
            if name not in stats:
                stats[name] = {"total": 0, "by_format": {}}
            fmt_key = fmt or "unknown"
            stats[name]["total"] += count
            stats[name]["by_format"][fmt_key] = count
        return stats

    def is_machine_translated(
        self, file_path: str, language: str, fmt: str = "", subtitle_type: str = "full"
    ) -> bool:
        """Whether the subtitle serving ``file_path`` in ``language`` is our own.

        Provenance is not visible on disk — a Sublarr-translated ``.de.ass`` and
        a provider ``.de.ass`` are indistinguishable there — but it is recorded
        here as ``source="machine_translation"``. Callers use this to keep a
        machine translation from counting as a finished result: it is the last
        resort, never the best available subtitle.

        Only the LATEST row for this video, language and (when given) format
        decides. A genuine subtitle downloaded after our translation replaced
        it; reading "any translation ever" would treat that genuine file as
        ours, and the re-seek would trash it for the next original it finds.
        ``fmt`` matters because our ASS and a later genuine SRT can sit next to
        the same video — each file has its own history. The same holds for
        ``subtitle_type``: a forced/HI sidecar is a separate file (#51).

        Keyed on the VIDEO path, which is what these rows carry (1 878 of 1 885
        on prod as of 2026-09-13; the handful of outliers hold the subtitle path
        instead and simply read as "not machine translated", which fails safe).
        """
        if not file_path:
            return False
        # Rows store the path as given; match it and its normalised form.
        paths = {file_path, os.path.normpath(file_path)}
        stmt = select(SubtitleDownload.source).where(
            SubtitleDownload.file_path.in_(paths), self._is_type(subtitle_type or "full")
        )
        if language:
            stmt = stmt.where(SubtitleDownload.language == language)
        if fmt:
            stmt = stmt.where(SubtitleDownload.format == fmt)
        stmt = stmt.order_by(
            SubtitleDownload.downloaded_at.desc(), SubtitleDownload.id.desc()
        ).limit(1)
        return self.session.execute(stmt).scalar() == "machine_translation"

    # ---- Provider Statistics -----------------------------------------------------

    def record_search(
        self,
        provider_name: str,
        success: bool,
        response_time_ms: float = None,
        had_results: bool | None = None,
        failure_kind: str | None = None,
    ):
        """Record a search attempt and update provider statistics.

        Two independent axes, deliberately not the same flag:

        ``success`` — did the call complete? This drives
        ``consecutive_failures`` (and through it auto-disable),
        ``last_failure_at`` and the reliability picture. A provider that
        answered correctly and simply found nothing is a **success** here;
        counting it as a failure would auto-disable healthy providers.

        ``had_results`` — did the search produce candidates? This drives
        ``successful_searches``, the numerator of ``result_rate``. Feeding it
        from ``success`` is what let a provider whose host no longer resolves
        in DNS report a 100% result rate over 1,666 searches with zero
        downloads (#198).

        ``had_results=None`` means "caller cannot tell" and falls back to
        ``success``, which keeps older call sites behaving as before.

        Uses weighted running average for response times:
            new_avg = (old_avg * (n-1) + new_time) / n
        """
        produced_results = success if had_results is None else bool(had_results)
        now = self._now()
        existing = self.session.get(ProviderStats, provider_name)

        if existing:
            total_searches = (existing.total_searches or 0) + 1
            consecutive_failures = 0 if success else (existing.consecutive_failures or 0) + 1

            existing.total_searches = total_searches
            existing.consecutive_failures = consecutive_failures

            if success:
                existing.last_success_at = now
                existing.last_search_at = now
                if produced_results:
                    existing.successful_searches = (existing.successful_searches or 0) + 1
            else:
                existing.failed_downloads = (existing.failed_downloads or 0) + 1
                existing.last_failure_at = now
                if failure_kind:
                    existing.last_failure_kind = failure_kind

            # Update response time averages
            if response_time_ms is not None:
                existing.last_response_time_ms = response_time_ms
                old_avg = existing.avg_response_time_ms or 0
                if total_searches > 1:
                    existing.avg_response_time_ms = (
                        old_avg * (total_searches - 1) + response_time_ms
                    ) / total_searches
                else:
                    existing.avg_response_time_ms = response_time_ms

            existing.updated_at = now
        else:
            entry = ProviderStats(
                provider_name=provider_name,
                total_searches=1,
                successful_searches=1 if (success and produced_results) else 0,
                last_failure_kind=None if success else failure_kind,
                successful_downloads=0,
                failed_downloads=0 if success else 1,
                avg_score=0,
                last_success_at=now if success else None,
                last_search_at=now if success else None,
                last_failure_at=now if not success else None,
                consecutive_failures=0 if success else 1,
                avg_response_time_ms=response_time_ms or 0,
                last_response_time_ms=response_time_ms or 0,
                updated_at=now,
            )
            self.session.add(entry)
        self._commit()

    def record_download(self, provider_name: str, score: int):
        """Record a successful download and update average score.

        Uses weighted running average for avg_score:
            new_avg = (old_avg * old_downloads + score) / new_downloads
        """
        now = self._now()
        existing = self.session.get(ProviderStats, provider_name)

        if existing:
            old_downloads = existing.successful_downloads or 0
            new_downloads = old_downloads + 1
            existing.successful_downloads = new_downloads

            if score > 0:
                old_avg = existing.avg_score or 0
                existing.avg_score = (old_avg * old_downloads + score) / new_downloads

            existing.last_success_at = now
            existing.last_download_at = now
            existing.consecutive_failures = 0
            existing.updated_at = now
        else:
            entry = ProviderStats(
                provider_name=provider_name,
                total_searches=0,
                successful_downloads=1,
                failed_downloads=0,
                avg_score=score,
                last_success_at=now,
                last_download_at=now,
                consecutive_failures=0,
                avg_response_time_ms=0,
                last_response_time_ms=0,
                updated_at=now,
            )
            self.session.add(entry)
        self._commit()

    def record_download_failure(self, provider_name: str):
        """Record a failed download attempt."""
        now = self._now()
        existing = self.session.get(ProviderStats, provider_name)

        if existing:
            existing.failed_downloads = (existing.failed_downloads or 0) + 1
            existing.consecutive_failures = (existing.consecutive_failures or 0) + 1
            existing.last_failure_at = now
            existing.updated_at = now
        else:
            entry = ProviderStats(
                provider_name=provider_name,
                total_searches=0,
                successful_downloads=0,
                failed_downloads=1,
                avg_score=0,
                last_failure_at=now,
                consecutive_failures=1,
                avg_response_time_ms=0,
                last_response_time_ms=0,
                updated_at=now,
            )
            self.session.add(entry)
        self._commit()

    def get_provider_stats(self, provider_name: str = None) -> dict:
        """Get provider statistics.

        Args:
            provider_name: Optional provider name. If None, returns all providers.

        Returns:
            If provider_name given: dict of stats or empty dict.
            If None: dict keyed by provider_name.
        """
        if provider_name:
            entry = self.session.get(ProviderStats, provider_name)
            if not entry:
                return {}
            return self._row_to_stats(entry)
        else:
            stmt = select(ProviderStats)
            entries = self.session.execute(stmt).scalars().all()
            return {e.provider_name: self._row_to_stats(e) for e in entries}

    def get_all_provider_stats(self) -> list:
        """Get all provider stats as a list of dicts."""
        stmt = select(ProviderStats)
        entries = self.session.execute(stmt).scalars().all()
        return [self._row_to_stats(e) for e in entries]

    def clear_provider_stats(self, provider_name: str) -> bool:
        """Clear stats for a specific provider. Returns True if deleted."""
        entry = self.session.get(ProviderStats, provider_name)
        if not entry:
            return False
        self.session.delete(entry)
        self._commit()
        return True

    # ---- Auto-disable logic ------------------------------------------------------

    def check_auto_disable(self, provider_name: str, threshold: int) -> bool:
        """Check if consecutive_failures >= threshold. If so, auto-disable.

        Returns True if the provider was disabled.
        """
        entry = self.session.get(ProviderStats, provider_name)
        if not entry:
            return False

        if (entry.consecutive_failures or 0) >= threshold:
            entry.auto_disabled = 1
            # Default cooldown: disabled until explicitly cleared
            entry.disabled_until = None
            entry.updated_at = self._now()
            self._commit()
            return True
        return False

    def auto_disable_provider(self, provider_name: str, cooldown_minutes: int = 30):
        """Auto-disable a provider with a cooldown period."""
        now = datetime.now(UTC)
        disabled_until = now + timedelta(minutes=cooldown_minutes)

        existing = self.session.get(ProviderStats, provider_name)
        if existing:
            existing.auto_disabled = 1
            existing.disabled_until = disabled_until
            existing.updated_at = now
        else:
            entry = ProviderStats(
                provider_name=provider_name,
                auto_disabled=1,
                disabled_until=disabled_until,
                updated_at=now,
            )
            self.session.add(entry)
        self._commit()
        logger.warning(
            "Provider %s auto-disabled until %s (%d min cooldown)",
            provider_name,
            disabled_until.isoformat(),
            cooldown_minutes,
        )

    def clear_auto_disable(self, provider_name: str) -> bool:
        """Manually clear auto-disable flag. Resets consecutive_failures to 0."""
        entry = self.session.get(ProviderStats, provider_name)
        if not entry:
            return False
        entry.auto_disabled = 0
        entry.disabled_until = None
        entry.consecutive_failures = 0
        entry.updated_at = self._now()
        self._commit()
        logger.info("Provider %s manually re-enabled (auto-disable cleared)", provider_name)
        return True

    def reset_consecutive_failures(self, provider_name: str) -> bool:
        """Forget a failure streak a passing test proved over; auto-disable stays as is."""
        entry = self.session.get(ProviderStats, provider_name)
        if not entry or not entry.consecutive_failures:
            return False
        entry.consecutive_failures = 0
        entry.updated_at = self._now()
        self._commit()
        return True

    def is_auto_disabled(self, provider_name: str, now: datetime | None = None) -> bool:
        """Check if a provider is currently auto-disabled.

        If the disabled_until time has passed, automatically clears the flag.
        ``now`` is injectable for fixed-clock callers (degradation check).
        """
        entry = self.session.get(ProviderStats, provider_name)
        if not entry:
            return False
        if not entry.auto_disabled:
            return False

        # Check if cooldown has expired
        disabled_until = entry.disabled_until
        if disabled_until:
            now = now or datetime.now(UTC)
            if disabled_until.tzinfo is None:
                disabled_until = disabled_until.replace(tzinfo=UTC)
            if disabled_until < now:
                # Cooldown expired, clear auto-disable
                entry.auto_disabled = 0
                entry.disabled_until = None
                entry.updated_at = now
                self._commit()
                logger.info("Provider %s auto-disable expired, re-enabled", provider_name)
                return False
        return True

    def get_disabled_providers(self) -> list:
        """Get all currently auto-disabled providers."""
        stmt = select(ProviderStats).where(ProviderStats.auto_disabled == 1)
        entries = self.session.execute(stmt).scalars().all()
        return [self._row_to_stats(e) for e in entries]

    def get_provider_health_history(self, provider_name: str = None, days: int = 7) -> list:
        """Get provider health history entries."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stmt = select(ProviderStats).where(ProviderStats.updated_at >= cutoff)
        if provider_name:
            stmt = stmt.where(ProviderStats.provider_name == provider_name)
        entries = self.session.execute(stmt).scalars().all()
        return [self._row_to_stats(e) for e in entries]

    def get_provider_success_rate(self, provider_name: str) -> float:
        """Get success rate for a provider (0.0 to 1.0)."""
        entry = self.session.get(ProviderStats, provider_name)
        if not entry or not entry.total_searches:
            return 0.0
        return (entry.successful_downloads or 0) / entry.total_searches

    def get_all_provider_stats_enriched(self) -> dict:
        """Fetch all provider stats with success_rate and auto_disabled in one query.

        Replaces the N+1 pattern of calling get_provider_success_rate() and
        is_provider_auto_disabled() per provider. Returns dict keyed by provider_name.
        """
        stmt = select(ProviderStats)
        entries = self.session.execute(stmt).scalars().all()
        now = datetime.now(UTC)
        result = {}
        for entry in entries:
            stats = self._row_to_stats(entry)
            total = entry.total_searches or 0
            downloads = entry.successful_downloads or 0
            results_with_hits = entry.successful_searches or 0
            # Backwards-compatible: success_rate is the legacy
            # downloads/searches ratio. download_rate is its new explicit
            # alias; result_rate is the new "provider returned hits" ratio.
            stats["download_rate"] = downloads / total if total > 0 else 0.0
            stats["success_rate"] = stats["download_rate"]
            stats["result_rate"] = results_with_hits / total if total > 0 else 0.0
            # Mirror is_auto_disabled() cooldown logic without DB write
            auto_disabled = bool(entry.auto_disabled)
            if auto_disabled and entry.disabled_until:
                du = entry.disabled_until
                if du.tzinfo is None:
                    du = du.replace(tzinfo=UTC)
                if du < now:
                    auto_disabled = False
            stats["auto_disabled"] = auto_disabled
            result[entry.provider_name] = stats
        return result

    # ---- Helpers -----------------------------------------------------------------

    def _row_to_stats(self, entry: ProviderStats) -> dict:
        """Convert a ProviderStats model to a dict."""
        return self._to_dict(entry)
