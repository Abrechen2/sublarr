"""Which provider delivers the subtitles that stay (Forgejo #7).

Built from the download history only, nothing is collected extra. A download
"is in use" when it is still the newest subtitle for its video, language and type;
one a later download (an upgrade, a manual choice) replaced is not. The share of
downloads in use says more about a provider than the raw count: a provider that
delivers a lot that is replaced soon after is busy, not good.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta


def build_leaderboard(days: int = 90) -> list[dict]:
    """Provider ranking over the last ``days`` days, best first."""
    from sqlalchemy import func

    from db.models.providers import SubtitleDownload as D
    from extensions import db

    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        db.session.query(D.id, D.provider_name, D.score, D.format, D.downloaded_at)
        .filter(D.downloaded_at >= since)
        .filter((D.source.is_(None)) | (D.source == "provider"))
        .all()
    )
    if not rows:
        return []
    newest = {
        row_id
        for (row_id,) in db.session.query(func.max(D.id)).group_by(
            D.file_path, D.language, func.coalesce(D.subtitle_type, "full")
        )
    }
    per_provider: dict[str, dict] = defaultdict(
        lambda: {"downloads": 0, "scores": [], "ass": 0, "in_use": 0, "last": None}
    )
    for row_id, provider, score, fmt, downloaded_at in rows:
        entry = per_provider[provider]
        entry["downloads"] += 1
        if entry["last"] is None or downloaded_at > entry["last"]:
            entry["last"] = downloaded_at
        if row_id in newest:
            entry["in_use"] += 1
            entry["scores"].append(score or 0)
            if (fmt or "").lower() in ("ass", "ssa"):
                entry["ass"] += 1
    board = []
    for provider, e in per_provider.items():
        in_use = e["in_use"]
        board.append(
            {
                "provider": provider,
                "downloads": e["downloads"],
                "in_use": in_use,
                "in_use_share": round(in_use / e["downloads"], 3),
                "avg_score": round(sum(e["scores"]) / in_use, 1) if in_use else 0.0,
                "ass_share": round(e["ass"] / in_use, 3) if in_use else 0.0,
                "last_download_at": e["last"].isoformat() if e["last"] else None,
            }
        )
    board.sort(key=lambda x: (-x["in_use"], -x["avg_score"], x["provider"]))
    for rank, entry in enumerate(board, start=1):
        entry["rank"] = rank
    return board
