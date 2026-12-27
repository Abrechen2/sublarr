"""Webhook routes package — /webhook/sonarr, /webhook/radarr, /webhook/jellyfin.

Split from the old ``routes/webhooks.py`` flat file (B1Wh). The three
provider-specific handlers live in sibling modules (``sonarr``,
``radarr``, ``jellyfin``) and register onto the shared ``bp``
Blueprint at import time.

The module-level helpers ``_spawn_pipeline`` + ``_webhook_auto_pipeline``
stay here — they're called by every handler and also used by tests as
patch targets (``patch("routes.webhooks._webhook_auto_pipeline")``).
Re-exports of ``emit_event`` and ``socketio`` keep the other two
documented patch paths alive.
"""

import hmac
import logging
import time  # noqa: F401 — ditto

from flask import (  # noqa: F401 — re-exported so handlers import from routes.webhooks
    Blueprint,
    current_app,
    jsonify,
    request,
)

from events import emit_event  # noqa: F401 — tests patch routes.webhooks.emit_event
from extensions import socketio  # noqa: F401 — tests patch routes.webhooks.socketio
from services.background_tasks import submit_background

bp = Blueprint("webhooks", __name__, url_prefix="/api/v1")


def webhook_authorized(settings) -> bool:
    """Whether the request carries the webhook secret (or, while allowed, the API key).

    The webhook secret opens these routes and nothing else, so Sonarr, Radarr
    and Jellyfin no longer have to hold the API key that also installs
    plugins (code check 2026-11-05, #71). The API key keeps working here until
    the operator turns ``webhook_legacy_auth`` off, so an update does not
    break existing connections.
    """
    provided = request.headers.get("X-Api-Key", "")
    if not provided:
        return False
    secret = getattr(settings, "webhook_secret", "")
    if isinstance(secret, str) and secret and hmac.compare_digest(provided, secret):
        return True
    api_key = getattr(settings, "api_key", "")
    if not (isinstance(api_key, str) and api_key):
        return False
    if getattr(settings, "webhook_legacy_auth", True) is False:
        return False
    return hmac.compare_digest(provided, api_key)


logger = logging.getLogger(__name__)


# Keys under which Sonarr/Radarr list the files of a completed *import
# operation*, as opposed to the single-file `episodeFile`/`movieFile` a
# per-file notification carries.
_COMPANION_FILE_KEYS = ("episodeFiles", "movieFiles")


def _log_pathless_download(service: str, event_type: str, data: dict) -> None:
    """Explain a Download event that carried no single file path.

    Sonarr v4.0.19 sends two notifications per import, both with
    ``eventType: "Download"``: one per file with the singular key, and one for
    the operation carrying ``episodeFiles`` (plural) plus ``fileCount``,
    ``sourcePath`` and ``destinationPath``. Prod 2026-08-15 showed them
    arriving strictly paired, within a second, for the same series — so the
    summary announces files that were already handled individually and
    skipping it loses nothing.

    Recognising that case matters for the log, not the response: both answer
    200/ignored. The first version of this skip warned once per import and
    claimed "Sonarr's own import did not produce a file", which is false —
    the files are right there under the plural key. A permanent warning stream
    of untrue warnings is exactly how a real webhook failure gets overlooked.

    An unrecognised pathless payload still warns, with its keys named: that
    diagnostic is what identified this shape in the first place, and the next
    surprise deserves the same treatment.
    """
    files = next(
        (data[k] for k in _COMPANION_FILE_KEYS if isinstance(data.get(k), list) and data[k]),
        None,
    )
    if files is not None:
        logger.info(
            "%s webhook: %s event is the import-summary companion (%d file(s) under a "
            "plural key) — the same files arrive individually and are handled there.",
            service,
            event_type,
            len(files),
        )
        return
    logger.warning(
        "%s webhook: %s event carried no file path and no file list — nothing to do. "
        "Payload keys: %s",
        service,
        event_type,
        sorted(data.keys()),
    )


def instance_for_webhook(kind: str, payload: dict | None, url_instance: str | None) -> str | None:
    """The configured Sonarr/Radarr instance that sent a webhook, or None for the default.

    ``?instance=`` on the webhook URL wins, then the ``instanceName`` Sonarr v4 and
    Radarr v5 put in the payload. A name that is not configured is ignored, so a
    stranger's payload cannot select an arbitrary key (Forgejo #69).
    """
    import config

    getter = config.get_radarr_instances if kind == "movie" else config.get_sonarr_instances
    try:
        known = {str(i.get("name") or "") for i in (getter() or [])}
    except Exception:  # noqa: BLE001 — unreadable configuration: the default instance
        return None
    for candidate in (url_instance, (payload or {}).get("instanceName")):
        if isinstance(candidate, str) and candidate in known:
            return candidate
    return None


def refresh_library_listing(kind: str, payload: dict | None, url_instance: str | None) -> None:
    """Refresh the cached library listing of the instance that just reported a change.

    Runs in the background; the Studio keeps getting the current list meanwhile and the
    next request sees the new series or movie. Never lets a failure reach the webhook.
    """
    try:
        instance = instance_for_webhook(kind, payload, url_instance)
        if kind == "movie":
            from radarr_client import get_radarr_client as get_client
        else:
            from sonarr_client import get_sonarr_client as get_client
        from library_cache import refresh_library_cache_of

        refresh_library_cache_of(get_client(instance))
    except Exception:  # noqa: BLE001 — a cache refresh must never fail a webhook
        logger.debug("library listing refresh after webhook failed", exc_info=True)


def resolve_webhook_instance(
    kind: str, payload: dict | None, url_instance: str | None
) -> tuple[str | None, str | None]:
    """``(instance, error)`` for a webhook.

    With several instances configured, a name that matches none of them (a typo in
    ``?instance=``, a differently named instance in the payload) is an error: falling back
    to the default instance would scan another title with the same number. ``?instance=``
    is validated on its own, before the payload. Without any name the owner of the default
    key is returned explicitly (its client and its stored scope are then the same
    instance even after a reorder), and the log says how to name it.
    """
    from routes._instance import configured_instance_names

    known = configured_instance_names(kind)
    configured = len(known)
    if url_instance and configured >= 2 and url_instance not in known:
        # Validated on its own: a valid payload name must not rescue a typo in the URL.
        return None, _unknown_instance(url_instance)
    instance = instance_for_webhook(kind, payload, url_instance)
    if instance is not None or configured < 2:
        return instance, None
    named = (payload or {}).get("instanceName")
    if named:
        return None, _unknown_instance(named)
    from services.instance_scope import default_instance_name

    owner = default_instance_name(kind)
    owner = owner if owner in known else known[0]
    logger.warning(
        "%s webhook without an instance name while %d instances are configured: using "
        "%r, the owner of the default key. Add ?instance=<name> to the webhook URL.",
        kind,
        configured,
        owner,
    )
    return owner, None


def _unknown_instance(name) -> str:
    return f"unknown instance {name!r}; use the exact name of a configured instance"


def _spawn_pipeline(
    file_path: str,
    title: str,
    series_id: int = None,
    movie_id: int = None,
    instance_name: str | None = None,
) -> None:
    """Start the auto-pipeline on a daemon thread with a Flask app context.

    The pipeline touches the DB (get_wanted_items_by_path, process_wanted_item)
    which requires a Flask-SQLAlchemy app context. A raw threading.Thread has
    none, so we capture the live app object from the request handler and push
    an explicit context inside the worker thread. Without this every DB call
    in the pipeline raises `Working outside of application context` and the
    whole auto-download flow silently fails.

    Wraps the worker body in a top-level try/except so any uncaught failure
    is logged and surfaced to the frontend via a `webhook_failed` SocketIO
    event. Without this wrapper the daemon thread dies silently on import
    errors, DB outages, etc., and the UI never learns the pipeline aborted.
    """
    from config import get_settings

    app = current_app._get_current_object()
    settings_snapshot = get_settings()

    def _run():
        with app.app_context():
            try:
                _webhook_auto_pipeline(
                    file_path,
                    title,
                    series_id,
                    movie_id,
                    settings_snapshot=settings_snapshot,
                    instance_name=instance_name,
                )
            except Exception as exc:
                logger.exception("Webhook pipeline crashed for %s: %s", file_path, exc)
                try:
                    socketio.emit(
                        "webhook_failed",
                        {
                            "file_path": file_path,
                            "title": title,
                            "error": "Webhook pipeline failed",
                        },
                    )
                except Exception:
                    logger.debug("webhook_failed emit failed", exc_info=True)

    submit_background(_run)


def _arr_exclusion(series_id, movie_id, settings, instance_name=None) -> str | None:
    """Why the series/movie is excluded from automatic work (Forgejo #83)."""
    from services.arr_exclusions import movie_exclusion, series_exclusion, tag_labels

    try:
        if series_id:
            from sonarr_client import get_sonarr_client

            sonarr = get_sonarr_client(instance_name)
            series = sonarr.get_series_by_id(series_id) if sonarr else None
            if series:
                labels = tag_labels(sonarr, getattr(settings, "sonarr_exclude_tags", ""))
                return series_exclusion(series, labels, settings)
        elif movie_id:
            from radarr_client import get_radarr_client

            radarr = get_radarr_client(instance_name)
            movie = radarr.get_movie_by_id(movie_id) if radarr else None
            if movie:
                labels = tag_labels(radarr, getattr(settings, "radarr_exclude_tags", ""))
                return movie_exclusion(movie, labels, settings)
    except Exception:
        # Unknown is not excluded: the scan applies the same check again.
        logger.warning("Webhook pipeline: exclusion check failed", exc_info=True)
    return None


def _webhook_auto_pipeline(
    file_path: str,
    title: str,
    series_id: int = None,
    movie_id: int = None,
    settings_snapshot=None,
    instance_name: str | None = None,
):
    """Full webhook automation pipeline: delay -> scan -> search -> translate.

    Each step is individually configurable. Emits WebSocket events at each stage.
    """
    from config import get_settings
    from db.jobs import create_job

    # Import _run_job from translate module for direct translation fallback
    from routes.translate import _run_job
    from services.wanted_scanner import get_scanner

    s = settings_snapshot or get_settings()
    delay = s.webhook_delay_minutes * 60

    emit_event(
        "webhook_received",
        {
            "file_path": file_path,
            "title": title,
            "delay_minutes": s.webhook_delay_minutes,
        },
    )

    # Step 1: Configurable delay (blocking sleep is safe here — this runs in a
    # dedicated background thread, HTTP response was already returned to the caller).
    # Long-term path: replace with RQ job so delay survives server restarts and
    # is visible in the job queue UI. See app.job_queue for the existing RQ setup.
    if delay > 0:
        logger.info("Webhook pipeline: waiting %d minutes...", s.webhook_delay_minutes)
        time.sleep(delay)

    result_info = {"file_path": file_path, "title": title, "steps": []}

    excluded = _arr_exclusion(series_id, movie_id, s, instance_name)
    if excluded:
        logger.info("Webhook pipeline: skipping %s (%s)", title, excluded)
        result_info["steps"].append({"skipped": excluded})
        socketio.emit("webhook_completed", result_info)
        return

    # Step 2: Auto-scan
    if s.webhook_auto_scan and series_id:
        try:
            scanner = get_scanner()
            scan_result = scanner.scan_series(series_id, instance_name=instance_name)
            result_info["steps"].append({"scan": scan_result})
            logger.info("Webhook pipeline: scan complete for series %d", series_id)
        except Exception as e:
            logger.warning("Webhook pipeline: scan failed: %s", e)
            result_info["steps"].append({"scan": {"error": "scan failed"}})
    elif s.webhook_auto_scan and movie_id:
        try:
            scanner = get_scanner()
            scan_result = scanner.scan_movie(movie_id, instance_name=instance_name)
            result_info["steps"].append({"scan": scan_result})
            logger.info("Webhook pipeline: scan complete for movie %d", movie_id)
        except Exception as e:
            logger.warning("Webhook pipeline: scan failed: %s", e)
            result_info["steps"].append({"scan": {"error": "scan failed"}})

    # Step 3: Auto-search + download via wanted system.
    # Runs process_wanted_item for EVERY wanted item tied to this file path —
    # one per target language (e.g. separate "de" and "en" entries for the same
    # episode). process_wanted_item internally respects settings.wanted_auto_translate:
    # when translation is disabled it still downloads target-language ASS/SRT
    # directly from providers (Steps 1+3 of process.py) and simply skips the
    # source-language + translate fallback (Steps 2/4/5).
    if s.webhook_auto_search:
        try:
            from db.wanted import get_wanted_items_by_path

            wanted_items = get_wanted_items_by_path(file_path)

            if not wanted_items:
                result_info["steps"].append({"search": "no wanted item found"})
            else:
                from wanted_search import process_wanted_item

                for item in wanted_items:
                    lang = item.get("target_language", "?")
                    try:
                        process_result = process_wanted_item(item["id"])
                        result_info["steps"].append({f"process_{lang}": process_result})
                        logger.info(
                            "Webhook pipeline: process_%s result: %s",
                            lang,
                            process_result.get("status"),
                        )
                    except Exception as inner:
                        logger.warning("Webhook pipeline: process_%s failed: %s", lang, inner)
                        result_info["steps"].append(
                            {f"process_{lang}": {"error": "process failed"}}
                        )
        except Exception as e:
            logger.warning("Webhook pipeline: search/process failed: %s", e)
            result_info["steps"].append({"search": {"error": "search failed"}})

    # Step 4: Fallback -- direct translate if auto_search is disabled but
    # webhook-level auto-translate is explicitly enabled.
    if not s.webhook_auto_search and s.webhook_auto_translate:
        job = create_job(file_path)
        _run_job(job)
        result_info["steps"].append({"translate": "direct"})

    socketio.emit("webhook_completed", result_info)
    logger.info("Webhook pipeline completed for: %s", file_path)

    # Send notification
    try:
        from notifier import send_notification

        send_notification(
            title=f"Sublarr: {title}",
            body=f"Subtitle pipeline completed for {title}",
            event_type="download",
        )
    except Exception as exc:
        logger.warning("Notification send failed in webhook handler: %s", exc)


# Import sub-modules LAST so their @bp.route decorators fire after bp + the
# helpers are defined. Each module imports `bp` from us and registers routes.
from routes.webhooks import jellyfin as _jellyfin  # noqa: F401, E402
from routes.webhooks import radarr as _radarr  # noqa: F401, E402
from routes.webhooks import sonarr as _sonarr  # noqa: F401, E402
