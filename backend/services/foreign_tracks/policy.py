"""Resolve the track variant policy for a file: global settings + overrides."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from services.foreign_tracks.select import TrackPolicy

logger = logging.getLogger(__name__)

_FIELDS = (
    "cleanup_track_variant_mode",
    "cleanup_keep_forced",
    "cleanup_keep_sdh",
    "cleanup_sidecar_policy",
)


def policy_from_settings(settings) -> TrackPolicy:
    return TrackPolicy(
        mode=getattr(settings, "cleanup_track_variant_mode", "all") or "all",
        keep_forced=bool(getattr(settings, "cleanup_keep_forced", True)),
        keep_sdh=bool(getattr(settings, "cleanup_keep_sdh", False)),
        sidecar_policy=getattr(settings, "cleanup_sidecar_policy", "keep_embedded")
        or "keep_embedded",
    )


def _from_resolved(resolved: dict) -> TrackPolicy:
    """Build a TrackPolicy from an ``inheritance_resolver.resolve_for_series/movie``
    result — a dict keyed by display name, each value a ResolvedSetting
    (``{"effective": ..., "source": ..., "chain": [...]}``)."""

    def effective(name):
        return resolved[name]["effective"]

    return TrackPolicy(
        mode=effective("cleanup_track_variant_mode"),
        keep_forced=bool(effective("cleanup_keep_forced")),
        keep_sdh=bool(effective("cleanup_keep_sdh")),
        sidecar_policy=effective("cleanup_sidecar_policy"),
    )


def resolve_policy(
    series_id: int | None = None,
    movie_id: int | None = None,
    instance_name: str | None = None,
) -> TrackPolicy | None:
    """Resolve the effective policy for a series or movie.

    A series/movie without a settings row inherits the global policy. A
    resolution ERROR returns None — never the global policy, which may strip
    more than the override the user configured (final review I5). Callers
    treat None as "do not strip now": the queue drain books CLEANUP_FAILED
    (retry), ``override_paths`` marks the set incomplete, and the preview
    answers 503.

    ``instance_name`` is the Sonarr/Radarr instance the id belongs to (None = the default
    instance): ids are only unique per instance (Forgejo #69).
    """
    from config import get_settings
    from db.models.core import MovieSettings, SeriesSettings
    from services.inheritance_resolver import resolve_for_movie, resolve_for_series
    from services.standalone_owner_keys import get_row

    settings = get_settings()
    try:
        if series_id:
            row = get_row(SeriesSettings, series_id, instance_name)
            if row is not None:
                return _from_resolved(
                    resolve_for_series(series=row, profile=None, global_cfg=settings)
                )
        if movie_id:
            row = get_row(MovieSettings, movie_id, instance_name)
            if row is not None:
                return _from_resolved(
                    resolve_for_movie(movie=row, profile=None, global_cfg=settings)
                )
    except Exception:  # noqa: BLE001 — reported as None; callers refuse to strip
        logger.warning(
            "track policy: override resolution failed (series=%s movie=%s) — not stripping",
            series_id,
            movie_id,
            exc_info=True,
        )
        return None
    return policy_from_settings(settings)


def _has_override(row) -> bool:
    return any(getattr(row, name, None) is not None for name in _FIELDS)


def _is_switched_off(row) -> bool:
    return getattr(row, "cleanup_foreign_tracks", None) is False


@dataclass(frozen=True)
class OverrideSet:
    """What the sweep needs from the series/movie settings, resolved once per slice.

    ``pairs``    (mapped folder, policy) for every title with a policy override.
    ``excluded`` mapped folders of titles with ``cleanup_foreign_tracks=False``
                 — files under them are never stripped (final review I7).
    ``complete`` False when any title could not be resolved; a caller must
                 not strip on an incomplete set.
    ``failed``   the unresolved titles, e.g. ``("series 21", "movie 4")``.
    """

    pairs: list[tuple[str, TrackPolicy]] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    complete: bool = True
    failed: tuple[str, ...] = ()


class _UnresolvedError(Exception):
    """A title whose folder or policy cannot be known right now."""


_HTTP_NOT_FOUND = 404


class _ArrProbe:
    """The Sonarr/Radarr client of one instance for one ``override_paths`` run.

    Series/movie settings rows are keyed by (instance, id): the rows of the
    default instance (scope "") are answered by ``get_sonarr_client()`` /
    ``get_radarr_client()`` without a name, the rows of a further instance by
    that instance's own client. Asking another instance could match an
    unrelated title that merely shares the id.

    A 404 confirms "missing" only while the arr itself answers its health
    check in the same run: a reverse proxy in front of a stopped arr answers
    404 to every path, and that must pause stripping, not drop every override
    (final review of the I4 fix). A client that gave no answer once is not
    asked again this run, so a dead arr costs one timeout, not one per title.
    """

    def __init__(self, kind: str, instance_name: str = ""):
        self.kind = kind
        # The scope of the rows this probe answers for: "" = the default instance,
        # otherwise the further instance's own name (Forgejo #69).
        self.instance_name = instance_name
        self._client = None
        self._resolved = False
        self._healthy: bool | None = None
        self._dead = False

    @property
    def label(self) -> str:
        return "Sonarr" if self.kind == "series" else "Radarr"

    def _get_client(self):
        if not self._resolved:
            self._client = self._client_for(self._owner_name())
            self._resolved = True
        return self._client

    def _owner_name(self) -> str | None:
        """The instance this probe answers for. The default key ("") belongs to the pinned
        owner, not to whichever instance is first in the list today (Forgejo #69)."""
        from services.instance_scope import default_instance_name

        return self.instance_name or default_instance_name(self.kind)

    def _client_for(self, name: str | None):
        """That instance's client; None when it is no longer configured — never the
        first instance's client in its place."""
        import config

        getter = (
            config.get_sonarr_instances if self.kind == "series" else config.get_radarr_instances
        )
        configured = {i.get("name") or "" for i in (getter() or [])}
        if name and configured and name not in configured:
            return None
        if self.kind == "series":
            from sonarr_client import get_sonarr_client

            return get_sonarr_client(name or None)
        from radarr_client import get_radarr_client

        return get_radarr_client(name or None)

    def _is_healthy(self, client) -> bool:
        if self._healthy is None:
            try:
                self._healthy = bool(client.health_check()[0])
            except Exception:  # noqa: BLE001 — cannot confirm, so not healthy
                logger.debug("track policy: %s health check failed", self.label, exc_info=True)
                self._healthy = False
        return self._healthy

    def _standalone_path(self, title_id: int) -> str:
        """Standalone mode (no arr configured): the settings id is a
        standalone series/movie id — the series detail and movie pages save
        overrides under it. A series maps to its folder, a movie to its file
        (movies can share a folder, so the folder would over-match).

        Raises ``_UnresolvedError`` when there is no such record, so an
        unconfigured arr with an unknown id still pauses the strip.
        """
        try:
            if self.kind == "series":
                from db.standalone import get_standalone_series

                path = (get_standalone_series(title_id) or {}).get("folder_path")
            else:
                from db.standalone import get_standalone_movies

                path = (get_standalone_movies(title_id) or {}).get("file_path")
        except Exception as exc:  # noqa: BLE001 — unreadable is unresolved, never "missing"
            raise _UnresolvedError(f"standalone lookup failed: {exc}") from exc
        if not path:
            raise _UnresolvedError(f"{self.label} is not configured")
        return path

    def path_of(self, title_id: int) -> str | None:
        """The title's folder, or None when the arr confirms it is gone.

        A negative id is the owner key of a standalone title
        (docs/specs/standalone-ids.md) and is resolved as one whatever arr is
        configured; so is a positive id without a configured arr (rows saved
        before 1.18.0). Standalone paths are returned as-is: they are local,
        no remote mapping. Raises ``_UnresolvedError`` for anything short of
        a confirmed answer.
        """
        if title_id < 0:
            return self._standalone_path(-title_id)
        client = self._get_client()
        if not client:
            return self._standalone_path(title_id)
        if self._dead:
            raise _UnresolvedError(f"{self.label} did not answer earlier in this run")
        if self.kind == "series":
            status, body = client.lookup_series(title_id)
        else:
            status, body = client.lookup_movie(title_id)
        if status is None:
            self._dead = True
            raise _UnresolvedError(f"no answer from {self.label}")
        if status == 200:
            path = (body or {}).get("path")
            if path:
                return path
            raise _UnresolvedError(f"{self.label} answered without a path")
        if status == _HTTP_NOT_FOUND and self._is_healthy(client):
            return None
        raise _UnresolvedError(f"{self.label} answered HTTP {status}")


def _settings_rows(kind: str, rows: list, key_col: str, probe) -> list[tuple[str, int, object]]:
    """``(kind, owner key, row)`` for the sweep, with the pre-1.18 fallback.

    With the arr configured every positive key is the arr's. Without it, a
    readable pre-1.18 standalone row is reported under its owner key
    (``resolve_policy`` reads it from there) and a superseded one (its title
    has an owner-key row or took its rows over) is left out.
    """
    pairs = [(int(getattr(r, key_col)), r) for r in rows]
    if probe.instance_name:
        # Only the default instance's rows can be pre-1.18 standalone rows.
        return [(kind, key, row) for key, row in pairs]
    # Only a positive key can be ambiguous; ask for the client only then.
    if not any(key > 0 for key, _ in pairs) or probe._get_client():
        return [(kind, key, row) for key, row in pairs]
    from services.standalone_owner_keys import legacy_ids_as_owner_keys

    return [(kind, key, row) for key, row in legacy_ids_as_owner_keys(kind, pairs)]


def override_paths() -> OverrideSet:
    """Resolve the folders of every series/movie with a policy override or with
    the cleanup switched off. Called once per sweep slice.

    - A title the default Sonarr/Radarr answers with HTTP 404, while that arr
      passes its health check, is skipped with a warning; it does not make
      the set incomplete (final review I4, see ``_ArrProbe``).
    - An unconfigured or unreachable arr, a raising lookup, or an
      unresolvable policy marks the set incomplete and names the title in
      ``failed``: the sweep must never strip more than configured because an
      override could not be read.
    - A title with ``cleanup_foreign_tracks=False`` lands in ``excluded``
      (final review I7), whatever policy overrides it also carries.
    """
    from config_utils import map_path
    from db.models.core import MovieSettings, SeriesSettings
    from extensions import db

    pairs: list[tuple[str, TrackPolicy]] = []
    excluded: list[str] = []
    failed: list[str] = []
    probes: dict[tuple[str, str], _ArrProbe] = {}

    def probe_for(kind: str, scope: str) -> _ArrProbe:
        if (kind, scope) not in probes:
            probes[(kind, scope)] = _ArrProbe(kind, scope)
        return probes[(kind, scope)]

    rows: list[tuple[str, int, object, str]] = []
    for kind, model, key_col in (
        ("series", SeriesSettings, "sonarr_series_id"),
        ("movie", MovieSettings, "radarr_movie_id"),
    ):
        by_scope: dict[str, list] = {}
        for row in db.session.query(model).all():
            by_scope.setdefault(row.instance_name or "", []).append(row)
        for scope, scope_rows in by_scope.items():
            rows += [
                (k, key, row, scope)
                for k, key, row in _settings_rows(kind, scope_rows, key_col, probe_for(kind, scope))
            ]
    for kind, title_id, row, scope in rows:
        switched_off = _is_switched_off(row)
        if not (switched_off or _has_override(row)):
            continue
        label = f"{kind} {title_id}" + (f" ({scope})" if scope else "")
        try:
            probe = probe_for(kind, scope)
            if title_id > 0 and not probe._get_client():
                # Without the arr, a positive key that is not a readable
                # pre-1.18 standalone row cannot be attributed: it may be the
                # unconfigured arr's (docs/specs/standalone-ids.md).
                raise _UnresolvedError(f"{label} may belong to an unconfigured arr")
            path = probe.path_of(title_id)
            if path is None:
                logger.warning(
                    "track policy: %s has settings but its arr no longer knows it — skipped",
                    label,
                )
                continue
            # Arr paths need remote-path mapping; standalone paths are local.
            path = map_path(path) if title_id > 0 and probe._get_client() else path
            if switched_off:
                excluded.append(path)
                continue
            if kind == "series":
                policy = resolve_policy(series_id=title_id, instance_name=scope or None)
            else:
                policy = resolve_policy(movie_id=title_id, instance_name=scope or None)
            if policy is None:
                raise _UnresolvedError("policy resolution failed")
            pairs.append((path, policy))
        except Exception as exc:  # noqa: BLE001 — one failing title must not abort the others
            failed.append(label)
            logger.warning(
                "track policy: %s unavailable (%s) — sweep will not strip until this resolves",
                label,
                exc,
                exc_info=not isinstance(exc, _UnresolvedError),
            )
    return OverrideSet(pairs=pairs, excluded=excluded, complete=not failed, failed=tuple(failed))


def _under(path: str, folder: str) -> bool:
    norm = os.path.normpath(path)
    root = os.path.normpath(folder)
    return norm == root or norm.startswith(root + os.sep)


def is_excluded(path: str, excluded: list[str]) -> bool:
    """Whether ``path`` lies inside one of the ``excluded`` folders."""
    return any(_under(path, folder) for folder in excluded)


def policy_for_path(
    path: str, overrides: list[tuple[str, TrackPolicy]], default: TrackPolicy
) -> TrackPolicy:
    """Longest matching folder prefix wins; a sibling folder that merely
    shares a text prefix (e.g. "Anime Two" vs "Anime") never matches."""
    best: tuple[int, TrackPolicy] | None = None
    for folder, policy in overrides:
        if _under(path, folder):
            root = os.path.normpath(folder)
            if best is None or len(root) > best[0]:
                best = (len(root), policy)
    return best[1] if best else default
