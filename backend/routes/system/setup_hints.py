"""Setup hint endpoints: the list behind the Settings badge, hide and show again."""

from flask import jsonify

from routes.system import bp
from services import setup_hints


@bp.route("/system/setup-hints", methods=["GET"])
def get_setup_hints():
    """Missing or broken setup and recommended features that are off.
    ---
    get:
      tags:
        - System
      summary: Setup hints
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: hints, count (not hidden) and checking (reachability still pending)
    """
    return jsonify(setup_hints.collect())


def _set_dismissed(hint_id: str, dismissed: bool):
    if hint_id not in setup_hints.RECOMMENDATIONS:
        required = {
            h["id"] for h in setup_hints.collect()["hints"] if h["severity"] == setup_hints.REQUIRED
        }
        if hint_id in required:
            return jsonify({"error": "required hints cannot be hidden"}), 400
        return jsonify({"error": "unknown hint"}), 404
    setup_hints.set_dismissed(hint_id, dismissed)
    return jsonify({"id": hint_id, "dismissed": dismissed})


@bp.route("/system/setup-hints/<hint_id>/dismiss", methods=["POST"])
def dismiss_setup_hint(hint_id: str):
    """Hide a recommended setup hint.
    ---
    post:
      tags:
        - System
      summary: Hide a setup hint
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: hint_id
          required: true
          schema: {type: string}
      responses:
        200:
          description: Hidden
        400:
          description: Required hints cannot be hidden
        404:
          description: Unknown hint
    """
    return _set_dismissed(hint_id, True)


@bp.route("/system/setup-hints/<hint_id>/dismiss", methods=["DELETE"])
def restore_setup_hint(hint_id: str):
    """Show a hidden setup hint again.
    ---
    delete:
      tags:
        - System
      summary: Show a setup hint again
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: hint_id
          required: true
          schema: {type: string}
      responses:
        200:
          description: Shown again
        404:
          description: Unknown hint
    """
    return _set_dismissed(hint_id, False)
