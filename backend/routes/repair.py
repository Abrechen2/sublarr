"""Repair API — restore subtitles the pre-1.6.6 pipeline damaged.

GET  /api/v1/repair/scan    — what is damaged, and where each original comes from
POST /api/v1/repair/run     — start a restore pass (dry_run writes nothing)
GET  /api/v1/repair/status  — progress of the running pass
GET  /api/v1/repair/wrong-episodes          — saved subtitles of another episode
POST /api/v1/repair/wrong-episodes/requeue  — block them for their video and search again
GET  /api/v1/repair/sparse-sidecars          — full sidecars with almost no dialogue, or cut off
POST /api/v1/repair/sparse-sidecars/requeue  — trash those sidecars (restorable) and search again
GET  /api/v1/repair/language-agreement       — sidecars the video's own evidence names as wrong: last result, progress
POST /api/v1/repair/language-agreement/run   — run it in the background (cancel: .../cancel)
POST /api/v1/repair/language-agreement/requeue  — trash the picked culprits (restorable), search again
GET  /api/v1/repair/duplicate-dialogue       — episodes of one series with the same dialogue: last result, progress
POST /api/v1/repair/duplicate-dialogue/run   — run that audit in the background (cancel: .../cancel)
POST /api/v1/repair/duplicate-dialogue/requeue  — trash the picked copies (restorable), search again
"""

import logging
import threading

from flask import Blueprint, current_app, jsonify, request

logger = logging.getLogger(__name__)

bp = Blueprint("repair", __name__, url_prefix="/api/v1/repair")


@bp.route("/scan", methods=["GET"])
def scan_damaged():
    """Report damaged sidecars and how each one's original can be recovered.

    Downloads nothing: the .bak check is a local hash comparison, and the damage
    check compares the file on disk against the hash recorded at download time.
    ---
    get:
      summary: Scan for subtitles damaged by the pre-1.6.6 processing pipeline
      parameters:
        - in: query
          name: language
          schema: {type: string}
          description: Restrict the scan to one language (e.g. "de").
      responses:
        200:
          description: Scan report
    """
    from services.repair.runner import order_local_first
    from services.repair.scanner import scan

    language = request.args.get("language") or None
    report = scan(language=language)

    # The same split the repair pass makes, so "backups only" never promises
    # work it will defer (an encoding candidate's .bak holds the damage too).
    local, remote = order_local_first(report.candidates)
    from_bak = len(local)
    needs_download: dict[str, int] = {}
    for candidate in remote:
        needs_download[candidate.provider] = needs_download.get(candidate.provider, 0) + 1

    return jsonify(
        {
            "damaged": report.repairable,
            "untouched": report.untouched,
            "missing_from_disk": report.missing_from_disk,
            "unresolvable": report.unresolvable,
            "quarantined": report.quarantined,
            "already_repaired": report.already_repaired,
            "unprovable_after_download": report.unprovable_after_download,
            "partially_repaired": len(report.partially_repaired),
            "partially_repaired_files": report.partially_repaired[:50],
            "recoverable_from_backup": from_bak,
            "needs_download": sum(needs_download.values()),
            "needs_download_by_provider": needs_download,
        }
    ), 200


@bp.route("/run", methods=["POST"])
def run_repair_job():
    """Start a repair pass in the background.

    ---
    post:
      summary: Restore damaged subtitles
      responses:
        202:
          description: Started
        409:
          description: A repair pass is already running
    """
    from services.repair import job

    body = request.get_json(silent=True) or {}
    language = body.get("language") or None
    dry_run = bool(body.get("dry_run", False))
    limit = body.get("limit")
    limit = int(limit) if limit else None
    local_only = bool(body.get("local_only", False))

    started = job.start(
        current_app._get_current_object(),
        language=language,
        dry_run=dry_run,
        limit=limit,
        local_only=local_only,
    )
    if not started:
        return jsonify({"error": "a repair pass is already running"}), 409

    return jsonify(
        {"status": "started", "dry_run": dry_run, "local_only": local_only, "language": language}
    ), 202


@bp.route("/status", methods=["GET"])
def repair_status():
    """Progress of the running (or last) repair pass.

    ---
    get:
      summary: Repair progress
      responses:
        200:
          description: Current state
    """
    from services.repair import job

    return jsonify(job.get_state()), 200


@bp.route("/wrong-episodes", methods=["GET"])
def wrong_episodes():
    """Saved automatic downloads whose winning release names another episode.

    Reads the database and the files' names only; downloads and changes nothing.
    ---
    get:
      summary: Find saved subtitles of another episode
      parameters:
        - in: query
          name: language
          schema: {type: string}
      responses:
        200:
          description: Findings
    """
    from services.wrong_episode_audit import scan_wrong_episodes

    findings = scan_wrong_episodes(language=request.args.get("language") or None)
    return jsonify({"count": len(findings), "findings": [f.as_dict() for f in findings]}), 200


_requeue_lock = threading.Lock()


@bp.route("/wrong-episodes/requeue", methods=["POST"])
def requeue_wrong_episodes():
    """Block each finding for its video, move the file to the trash, search again.

    The findings are computed here, not taken from the request.
    ---
    post:
      summary: Requeue saved subtitles of another episode
      responses:
        202:
          description: Started
        409:
          description: Already running
    """
    body = request.get_json(silent=True) or {}
    language = body.get("language") or None
    if not _requeue_lock.acquire(blocking=False):
        return jsonify({"error": "a requeue is already running"}), 409
    app = current_app._get_current_object()

    def _run():
        try:
            with app.app_context():
                from services.wrong_episode_audit import requeue_findings, scan_wrong_episodes

                requeue_findings(scan_wrong_episodes(language=language))
        except Exception as exc:  # noqa: BLE001 — a background thread must log, not die silently
            logger.exception("wrong-episode requeue failed: %s", exc)
        finally:
            _requeue_lock.release()

    try:
        threading.Thread(target=_run, name="wrong-episode-requeue", daemon=True).start()
    except Exception:
        # Only the worker releases the lock; without one it would stay held.
        _requeue_lock.release()
        raise
    return jsonify({"status": "started", "language": language}), 202


@bp.route("/sparse-sidecars", methods=["GET"])
def sparse_sidecars():
    """Full sidecars of wanted languages that hold almost no dialogue or stop early.

    Reads the sidecars and the cached video lengths; downloads and changes nothing.
    ---
    get:
      summary: Find sparse and truncated full-subtitle sidecars
      parameters:
        - in: query
          name: language
          schema: {type: string}
      responses:
        200:
          description: Findings (verdict sparse, truncated or unclear)
    """
    from services.sparse_sidecar_audit import scan_sparse_sidecars

    findings = scan_sparse_sidecars(language=request.args.get("language") or None)
    return jsonify({"count": len(findings), "findings": [f.as_dict() for f in findings]}), 200


_sparse_requeue_lock = threading.Lock()


@bp.route("/sparse-sidecars/requeue", methods=["POST"])
def requeue_sparse_sidecars():
    """Move the picked sparse or truncated sidecars to the restorable trash and search again.

    Needs an explicit selection: ``{"paths": [...]}`` (the ``sidecar`` of each finding to
    take) or ``{"confirm_count": n}`` for all of them, where ``n`` must be the number the
    audit reports right now. The findings are computed here; a path only selects among
    them. ``unclear`` findings (karaoke-heavy ASS the dialogue counter cannot judge) are
    never taken.
    ---
    post:
      summary: Requeue sparse and truncated sidecars
      responses:
        202:
          description: Started
        400:
          description: Neither paths nor confirm_count given, or malformed
        409:
          description: Already running, or confirm_count is not the current number
    """
    from services.sparse_sidecar_audit import REQUEUE_VERDICTS, scan_sparse_sidecars

    body = request.get_json(silent=True) or {}
    language = body.get("language") or None
    paths = body.get("paths")
    confirm_count = body.get("confirm_count")
    if paths is not None:
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
            return jsonify({"error": "paths must be a non-empty list of sidecar paths"}), 400
    elif not isinstance(confirm_count, int) or isinstance(confirm_count, bool):
        return jsonify({"error": "give paths, or confirm_count for all findings"}), 400
    if not _sparse_requeue_lock.acquire(blocking=False):
        return jsonify({"error": "a requeue is already running"}), 409
    try:
        findings = [
            f for f in scan_sparse_sidecars(language=language) if f.verdict in REQUEUE_VERDICTS
        ]
        if paths is not None:
            picked = set(paths)
            findings = [f for f in findings if f.sidecar in picked]
        elif confirm_count != len(findings):
            _sparse_requeue_lock.release()
            return jsonify(
                {"error": "the number of findings has changed", "count": len(findings)}
            ), 409
    except Exception:
        _sparse_requeue_lock.release()
        raise
    app = current_app._get_current_object()

    def _run():
        try:
            with app.app_context():
                from services.sparse_sidecar_audit import requeue_findings

                requeue_findings(findings)
        except Exception as exc:  # noqa: BLE001 — a background thread must log, not die silently
            logger.exception("sparse-sidecar requeue failed: %s", exc)
        finally:
            _sparse_requeue_lock.release()

    try:
        threading.Thread(target=_run, name="sparse-sidecar-requeue", daemon=True).start()
    except Exception:
        _sparse_requeue_lock.release()
        raise
    return jsonify({"status": "started", "language": language, "count": len(findings)}), 202


def _audit_answer(job, empty: dict):
    """The last finished result of an audit job plus the progress of a running pass."""
    state = job.state()
    last = state["last"] or {}
    return jsonify(
        {
            **empty,
            **(last.get("result") or {}),
            "scanned": bool(last),
            "finished_at": last.get("finished_at"),
            "params": last.get("params") or {},
            "job": state["job"],
        }
    ), 200


def _start_audit(job, params: dict):
    from services import audit_jobs

    if not audit_jobs.start(job, current_app._get_current_object(), params):
        return jsonify({"error": "this audit is already running", "code": "busy"}), 409
    return jsonify({"status": "started", "params": params}), 202


#: Embedded tracks one pass of the language-agreement job may extract at most.
_MAX_AGREEMENT_EXTRACTS = 20000


@bp.route("/language-agreement", methods=["GET"])
def language_agreement():
    """Sidecars that do not belong to their video, named by evidence: the last result.

    The audit reads every sidecar of the library, so it runs in the background
    (``POST /language-agreement/run``). This answers at once with the last finished
    result (``scanned`` false when there is none yet) and ``job``, the progress of a
    running pass. A finding names the ``culprit`` sidecar, its ``kind``
    (``wrong_episode_or_content`` or ``misaligned``) and the ``evidence`` codes: an
    embedded track, the video's length or the same dialogue next to another episode.
    ``unclear`` counts disagreements nothing could attribute (never listed);
    ``pending`` counts videos whose embedded tracks a later pass still has to read.
    ---
    get:
      summary: Last result and progress of the language-agreement audit
      responses:
        200:
          description: Findings of the last finished pass, job progress
    """
    from services import audit_jobs

    empty = {"count": 0, "findings": [], "unclear": 0, "pending": 0, "videos": 0}
    return _audit_answer(audit_jobs.language_agreement, empty)


@bp.route("/language-agreement/run", methods=["POST"])
def run_language_agreement():
    """Start the language-agreement audit in the background. Reads only.

    ``max_extracts`` caps the embedded tracks this pass extracts (default: the job's
    own cap); what is left is ``pending`` and read by the next pass from the cache on.
    ---
    post:
      summary: Run the language-agreement audit
      responses:
        202: {description: Started}
        400: {description: max_extracts is not a number}
        409: {description: Already running}
    """
    from services import audit_jobs

    body = request.get_json(silent=True) or {}
    max_extracts = body.get("max_extracts")
    if max_extracts is not None:
        if isinstance(max_extracts, bool) or not isinstance(max_extracts, int):
            return jsonify({"error": "max_extracts must be a whole number"}), 400
        max_extracts = max(0, min(max_extracts, _MAX_AGREEMENT_EXTRACTS))
    params = {
        "language": body.get("language") or None,
        # Off by default: a translation-based text tiebreaker for shifted findings.
        "text_check": bool(body.get("text_check")),
        "max_extracts": max_extracts,
    }
    return _start_audit(audit_jobs.language_agreement, params)


@bp.route("/language-agreement/cancel", methods=["POST"])
def cancel_language_agreement():
    """Stop a running language-agreement audit after the video it is reading."""
    from services import audit_jobs

    return jsonify({"cancelling": audit_jobs.language_agreement.cancel()}), 200


@bp.route("/language-agreement/requeue", methods=["POST"])
def requeue_language_agreement():
    """Trash the picked culprit sidecars (restorable) and search their language again.

    ``items`` is a list of ``{video, language}``; only sidecars the evidence still
    names are accepted, the reference side of a finding never is. An item may also
    carry the finding's ``path`` (plus ``mtime_ns`` and ``size``): it is then skipped
    unless the culprit is still exactly that unchanged file.
    ---
    post:
      summary: Requeue the picked culprits of the language-agreement audit
      responses:
        200:
          description: How many were requeued
        400:
          description: items is malformed
    """
    from services.language_agreement_audit import requeue_findings

    body = request.get_json(silent=True) or {}
    items = body.get("items")
    if not isinstance(items, list) or not all(
        isinstance(i, dict)
        and isinstance(i.get("video"), str)
        and isinstance(i.get("language"), str)
        and (i.get("path") is None or isinstance(i["path"], str))
        for i in items
    ):
        return jsonify({"error": "items must be a list of {video, language, path?}"}), 400
    chosen = [(i["video"], i["language"]) for i in items]
    exact = {(i["video"], i["language"]): i for i in items if i.get("path")}
    if exact:
        return jsonify({"requeued": requeue_findings(chosen, exact=exact)}), 200
    return jsonify({"requeued": requeue_findings(chosen)}), 200


@bp.route("/duplicate-dialogue", methods=["GET"])
def duplicate_dialogue():
    """Different episodes of one series whose sidecars hold the same dialogue: the last result.

    The audit reads every sidecar once (fingerprints are cached, also across restarts),
    which takes minutes on a large library, so it runs in the background
    (``POST /duplicate-dialogue/run``). This answers at once with the last finished
    result (``scanned`` false when there is none yet) and ``job``, the progress of a
    running pass.
    ---
    get:
      summary: Last result and progress of the duplicate-dialogue audit
      responses:
        200:
          description: Groups with all their members, job progress
    """
    from services import audit_jobs

    return _audit_answer(
        audit_jobs.duplicate_dialogue,
        {"count": 0, "groups": [], "files_read": 0, "capped": False, "cancelled": False},
    )


@bp.route("/duplicate-dialogue/run", methods=["POST"])
def run_duplicate_dialogue():
    """Start the duplicate-dialogue audit in the background. Reads only.

    ``instance`` restricts it to one Sonarr instance, ``language`` to one language.
    ---
    post:
      summary: Run the duplicate-dialogue audit
      responses:
        202: {description: Started}
        409: {description: Already running}
    """
    from routes._instance import SERIES, validated_instance
    from services import audit_jobs

    body = request.get_json(silent=True) or {}
    params = {
        "language": body.get("language") or None,
        "instance": validated_instance(SERIES, body.get("instance")),
    }
    return _start_audit(audit_jobs.duplicate_dialogue, params)


@bp.route("/duplicate-dialogue/cancel", methods=["POST"])
def cancel_duplicate_dialogue():
    """Stop a running duplicate-dialogue audit after the file it is reading."""
    from services import audit_jobs

    return jsonify({"cancelling": audit_jobs.duplicate_dialogue.cancel()}), 200


@bp.route("/duplicate-dialogue/requeue", methods=["POST"])
def requeue_duplicate_dialogue():
    """Trash the picked sidecars (restorable) and search their languages again.

    ``{"paths": [...]}`` is required: the user's picks from groups the audit still
    reports. There is no "everything the audit flags" mode: a file is only moved when
    it was named. At most 200 paths per request (400 otherwise).
    ---
    post:
      summary: Requeue copies of another episode's dialogue
      responses:
        200:
          description: How many were requeued
        400:
          description: paths is missing or malformed
    """
    from services.duplicate_dialogue_audit import MAX_REQUEUE_PATHS, requeue_paths

    body = request.get_json(silent=True) or {}
    paths = body.get("paths")
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        return jsonify({"error": "paths must be a non-empty list of sidecar paths"}), 400
    if len(set(paths)) > MAX_REQUEUE_PATHS:
        return jsonify({"error": f"at most {MAX_REQUEUE_PATHS} paths per request"}), 400
    return jsonify({"requeued": requeue_paths(paths)}), 200
