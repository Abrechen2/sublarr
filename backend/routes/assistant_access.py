"""MCP bridge. A connector can propose one change, only an independent UI session can execute it."""

import hashlib
import secrets
import time
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from flask import Blueprint, abort, jsonify, request, send_file, session

import ui_auth
from config import get_settings
from db.models.assistant_access import Connector, Proposal
from db.models.cleanup import SubtitleHash
from db.models.core import Job, WantedItem
from extensions import db, limiter
from security_utils import is_safe_path
from services.repair import job, runner, scanner
from subtitle_filename import find_existing_bak
from subtitle_tags import valid_tag

bp = Blueprint("assistant_access", __name__)
ADMIN = "/api/v1/assistant-access"
READ = {"overview", "wanted", "activity", "models", "repair_status", "library"}
ACTIONS = {
    "reader": READ,
    "reviewer": READ | {"inspect_subtitles", "check_text", "repair_preview", "wrong_episodes"},
}
ACTIONS["operator"] = ACTIONS["reviewer"] | {"request_restore", "request_status"}
WARNING = "WARNING: This can replace a subtitle file. Review its path, language and backup in Sublarr. No provider downloads or automatic retries. A versioned backup is required. No file has been changed."


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _now():
    return int(time.time())


def _human():
    from proxy_auth import request_has_valid_proxy_auth

    if not (
        (ui_auth.has_valid_session() and not session.get("ui_free"))
        or request_has_valid_proxy_auth()
    ):
        abort(403)
    if request.method != "GET" and not request.is_json:
        abort(415)


def _active(grant):
    return grant and not grant.revoked and grant.expires > _now()


@bp.after_request
def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get(ADMIN + "/download")
def download():
    _human()
    backend = Path(__file__).resolve().parents[1]
    root = backend / "mcp_bundle"
    if not root.is_dir():
        root = backend.parent / "integrations" / "mcp"
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name in ("server.py", "smoke.py", "README.md"):
            archive.write(root / name, name)
    data.seek(0)
    return send_file(
        data, mimetype="application/zip", as_attachment=True, download_name="sublarr-mcp.zip"
    )


@bp.get(ADMIN)
def grants():
    _human()
    clients = Connector.query.filter_by(revoked=False).order_by(Connector.expires.desc()).all()
    requests = Proposal.query.order_by(Proposal.expires.desc()).limit(100).all()
    return jsonify(
        clients=[
            dict(id=g.id, label=g.label, role=g.role, expires=g.expires, last_used=g.last_used)
            for g in clients
        ],
        requests=[
            dict(
                id=p.id,
                owner=p.owner,
                path=p.path,
                language=p.language,
                expires=p.expires,
                status="expired" if p.status == "pending" and p.expires <= _now() else p.status,
            )
            for p in requests
        ],
    )


@bp.post(ADMIN)
@limiter.limit("10 per minute")
def issue():
    _human()
    body = request.get_json()
    if not isinstance(body, dict):
        abort(400)
    label, role = body.get("label"), body.get("role")
    if (
        not isinstance(label, str)
        or not 1 <= len(label.strip()) <= 80
        or not isinstance(role, str)
        or role not in ACTIONS
    ):
        abort(400)
    token = secrets.token_urlsafe(36)
    grant = Connector(
        id=uuid4().hex,
        label=label.strip(),
        role=role,
        digest=_digest(token),
        expires=_now() + 30 * 86400,
    )
    db.session.add(grant)
    db.session.commit()
    return jsonify(
        credential=token, id=grant.id
    ), 201  # secret-response-reviewed: one-time UI-only connector credential


@bp.post(ADMIN + "/<identifier>/revoke")
def revoke(identifier):
    _human()
    grant = db.session.get(Connector, identifier)
    if not grant:
        abort(404)
    grant.revoked = True
    Proposal.query.filter_by(owner=identifier, status="pending").update({"status": "revoked"})
    db.session.commit()
    return jsonify(status="revoked")


def _safe(path):
    return bool(
        path
        and Path(path).is_file()
        and not Path(path).is_symlink()
        and is_safe_path(str(path), get_settings().media_path)
    )


def _version(c):
    try:
        return _read_version(c)
    except OSError:
        return None


def _read_version(c):
    path = c.file_path
    if not _safe(path) or c.kind == "encoding":
        return None
    if not _safe(find_existing_bak(path)):
        return None
    original = runner._pristine_bak(c)
    if original is None:
        return None
    return _digest(
        repr(
            (
                path,
                c.language,
                c.kind,
                c.fmt,
                c.original_hash,
                c.provider,
                c.subtitle_id,
                hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                hashlib.sha256(original).hexdigest(),
            )
        )
    )


def _get_candidate(language, ref, path):
    if not _safe(path):
        return None
    for c in scanner.scan(language=language, paths=[path]).candidates:
        if c.file_path == path and c.language == language and _version(c) == ref:
            return c
    return None


@bp.post(ADMIN + "/<identifier>/decision")
def decide(identifier):
    _human()
    body = request.get_json()
    action = body.get("action") if isinstance(body, dict) else None
    if action not in ("approve", "reject"):
        abort(400)
    p = db.session.get(Proposal, identifier)
    if not p or not _active(db.session.get(Connector, p.owner)):
        abort(409)
    if p.status != "pending" or p.expires <= _now():
        abort(409)
    if action == "approve" and body.get("confirm") is not True:
        abort(400)
    # Targeted validation outside the global repair lock, then a short
    # fingerprint recheck immediately before the local-only write.
    c = _get_candidate(p.language, p.fingerprint, p.path) if action == "approve" else None
    with job._lock:
        if action == "approve" and job.is_running():
            abort(409)
        status = "running" if action == "approve" else "rejected"
        rows = (
            Proposal.query.filter_by(id=identifier, status="pending")
            .filter(Proposal.expires > _now())
            .update({"status": status})
        )
        if rows != 1:
            db.session.rollback()
            abort(409)
        db.session.commit()
        if status == "running":
            try:
                if (
                    not c
                    or c.file_path != p.path
                    or _version(c) != p.fingerprint
                    or not _active(db.session.get(Connector, p.owner, populate_existing=True))
                ):
                    status = "stale"
                else:
                    status = runner.repair_one(c, dry_run=False, local_only=True).status
            except Exception:
                db.session.rollback()
                status = "error"
            p.status = status
            db.session.commit()
    return jsonify(status=status)


def _preview(language, limit, cursor):
    query = db.session.query(SubtitleHash.id, SubtitleHash.file_path).filter(
        SubtitleHash.id > cursor
    )
    if language:
        query = query.filter(SubtitleHash.language == language)
    rows = query.order_by(SubtitleHash.id).limit(limit + 1).all()
    paths = {path: i for i, path in rows[:limit] if _safe(path)}
    report = scanner.scan(language=language, paths=list(paths))
    result = []
    for c in report.candidates:
        if len(result) >= limit:
            break
        if c.file_path not in paths or not _safe(c.file_path):
            continue
        ref = _version(c)
        result.append(
            dict(
                file=Path(c.file_path).name,
                language=c.language,
                reason=c.kind,
                provider=c.provider,
                file_ref=f"{paths[c.file_path]}:{ref}" if ref else None,
                can_request_restore=ref is not None,
                verified_local_backup=ref is not None,
            )
        )
    return dict(
        warning=WARNING,
        files=result,
        next_cursor=str(rows[limit - 1][0]) if len(rows) > limit else None,
        scanned=len(paths),
        page_candidates=len(report.candidates),
        quarantined=report.quarantined,
        unavailable=report.unresolvable,
        downloads=0,
        changed=0,
    )


def _call(g, tool, args):
    limit = args.get("limit", 20)
    if type(limit) is not int or not 1 <= limit <= 50:
        abort(400)
    language = args.get("language", "")
    if not isinstance(language, str) or (language and not valid_tag(language)):
        abort(400)
    if tool == "overview":
        from version import __version__

        return dict(
            version=__version__,
            wanted=WantedItem.query.filter_by(status="wanted").count(),
            active_repair=job.is_running(),
            studio=get_settings().studio_enabled,
        )
    if tool == "library":
        from routes.library.list import get_library

        data = get_library().get_json()
        q = args.get("query", "").casefold()
        return {
            key: [
                {k: row.get(k) for k in ("id", "title", "year", "missing_count", "episodes")}
                for row in data.get(key, [])
                if q in str(row.get("title", "")).casefold()
            ][:limit]
            for key in ("movies", "series")
        }
    if tool == "activity":
        return dict(
            items=[
                dict(id=j.id, file=Path(j.file_path).name, status=j.status)
                for j in Job.query.order_by(Job.created_at.desc()).limit(limit)
            ]
        )
    if tool == "wanted":
        query = WantedItem.query.filter_by(status="wanted")
        if language:
            query = query.filter_by(target_language=language)
        return dict(
            items=[
                dict(
                    id=i.id,
                    title=i.title,
                    episode=i.season_episode,
                    language=i.target_language,
                    attempts=i.search_count,
                )
                for i in query.order_by(WantedItem.id.desc()).limit(limit)
            ]
        )
    if tool == "repair_status":
        return {k: v for k, v in job.get_state().items() if isinstance(v, (bool, int))}
    if tool == "models":
        from services.studio_models import options

        if not get_settings().studio_enabled:
            abort(403)
        return {
            k: [
                {key: x[key] for key in ("id", "name", "destination", "blocked") if key in x}
                for x in rows
            ]
            for k, rows in options().items()
        }
    if tool == "inspect_subtitles":
        from services.sidecar_scan import scan_subtitle_sidecars

        row = db.session.get(WantedItem, args.get("item_id"))
        if not row or not _safe(row.file_path):
            abort(404)
        return dict(
            items=[
                dict(
                    file=Path(x["path"]).name,
                    language=x["language"],
                    format=x["format"],
                    size=x["size_bytes"],
                )
                for x in scan_subtitle_sidecars(row.file_path)[:limit]
            ]
        )
    if tool == "check_text":
        from subtitle_script import script_mismatch

        text = args.get("text", "")
        if not text or not language:
            abort(400)
        return dict(
            script_warning=script_mismatch(text, language, min_letters=4),
            replacement_characters=text.count("\ufffd"),
            characters=len(text),
            lines=len(text.splitlines()),
        )
    cursor = args.get("cursor", "0")
    if (
        not isinstance(cursor, str)
        or not cursor.isascii()
        or not cursor.isdecimal()
        or len(cursor) > 18
    ):
        abort(400)
    if tool == "wrong_episodes":
        from sqlalchemy import func

        from db.models.providers import SubtitleDownload
        from services.wrong_episode_audit import scan_wrong_episodes

        # Findings are keyed by file, so page by file: each path once, at the
        # position of its first download (stable, keeps the numeric cursor).
        first = func.min(SubtitleDownload.id)
        query = db.session.query(first, SubtitleDownload.file_path)
        if language:
            query = query.filter(SubtitleDownload.language == language)
        rows = (
            query.group_by(SubtitleDownload.file_path)
            .having(first > int(cursor))
            .order_by(first)
            .limit(limit + 1)
            .all()
        )
        paths = [p for _, p in rows[:limit] if _safe(p)]

        return dict(
            next_cursor=str(rows[limit - 1][0]) if len(rows) > limit else None,
            warning="Possible episode mismatches only. Inspect manually. No quarantine, search or deletion performed.",
            findings=[
                dict(
                    file=Path(x.sidecar).name,
                    language=x.language,
                    reason=x.reason,
                    manual=x.format_changed or x.unverified,
                )
                for x in scan_wrong_episodes(language or None, paths=paths)[:limit]
            ],
        )
    if tool == "repair_preview":
        return _preview(language or None, limit, int(cursor))
    if tool == "request_restore":
        if not language or not args.get("file_ref"):
            abort(400)
        key, _, fingerprint = args["file_ref"].partition(":")
        if not key.isascii() or not key.isdecimal() or len(key) > 18 or len(fingerprint) != 64:
            abort(409)
        row = db.session.get(SubtitleHash, int(key))
        c = _get_candidate(language, fingerprint, row.file_path) if row else None
        if not c:
            abort(409)
        if (
            Proposal.query.filter_by(owner=g.id, status="pending")
            .filter(Proposal.expires > _now())
            .count()
            >= 10
        ):
            abort(429)
        p = Proposal(
            id=uuid4().hex,
            owner=g.id,
            path=c.file_path,
            language=c.language,
            fingerprint=fingerprint,
            expires=_now() + 600,
        )
        db.session.add(p)
        db.session.commit()
        return dict(
            warning=WARNING,
            status=p.status,
            file=Path(p.path).name,
            request_id=p.id,
            expires=p.expires,
        )
    if tool == "request_status":
        p = Proposal.query.filter_by(owner=g.id, id=args.get("request_id")).first_or_404()
        return dict(status="expired" if p.status == "pending" and p.expires <= _now() else p.status)
    abort(404)


@bp.post("/connector/v1/<tool>")
@limiter.limit("90 per minute")
@limiter.limit(
    "6 per minute",
    deduct_when=lambda response: (
        request.view_args["tool"] in ("request_restore", "repair_preview", "wrong_episodes")
    ),
)
def invoke(tool):
    # No redirect, API key, browser cookie, password-free mode or SSO grants this access.
    if request.headers.get("Origin") or not request.is_json:
        abort(403)
    if request.content_length is None or request.content_length > 16384:
        abort(413)
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme != "Bearer" or len(token) != 48:
        abort(401)
    grant = Connector.query.filter_by(digest=_digest(token)).first()
    if not _active(grant):
        abort(401)
    if tool == "capabilities":
        return jsonify(role=grant.role, tools=sorted(ACTIONS[grant.role]))
    if tool not in ACTIONS[grant.role]:
        abort(403)
    args = request.get_json()
    if not isinstance(args, dict) or any(
        not isinstance(value, str) or len(value) > 4096
        for key, value in args.items()
        if key not in ("limit", "item_id")
    ):
        abort(400)
    if "item_id" in args and type(args["item_id"]) is not int:
        abort(400)
    result = _call(grant, tool, args)
    grant.last_used = _now()
    db.session.commit()
    return jsonify(result)
