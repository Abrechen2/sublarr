"""Read-only examples for the risk dialog of destructive automations.

GET /api/v1/automation/examples?kind=<setting key>&limit=3 — up to three real before/after
examples computed in dry mode on the user's library. Writes nothing.
"""

import logging

from flask import Blueprint, jsonify, request

logger = logging.getLogger(__name__)

bp = Blueprint("automation", __name__, url_prefix="/api/v1/automation")


@bp.route("/examples", methods=["GET"])
def examples():
    """Real before/after examples of what a destructive setting would do to the library.

    ``kind`` is a setting that needs a risk acknowledgement (see "Risk acknowledgement" in
    docs/API.md). The processing function runs in dry mode on at most 200 sidecars of the
    library within about 2 seconds; the answer is cached for 60 seconds. An empty list means
    nothing would change or the setting has no preview. Nothing is written, moved or deleted.
    ---
    get:
      tags:
        - Automation
      summary: Real examples for a risky automation
      parameters:
        - {name: kind, in: query, required: true, schema: {type: string}}
        - {name: limit, in: query, schema: {type: integer, default: 3, maximum: 3}}
      responses:
        200:
          description: "{examples: [{label, before, after}], scanned: n}"
        400:
          description: Unknown kind
    """
    from services import automation_examples

    kind = (request.args.get("kind") or "").strip()
    if not automation_examples.known_kind(kind):
        return jsonify({"error": "unknown kind", "code": "unknown_kind"}), 400
    try:
        limit = int(request.args.get("limit") or automation_examples.MAX_EXAMPLES)
    except ValueError:
        return jsonify({"error": "limit must be an integer"}), 400
    return jsonify(automation_examples.compute(kind, limit)), 200
