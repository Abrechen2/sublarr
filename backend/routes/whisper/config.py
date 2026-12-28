"""Whisper global config routes: /config GET+PUT."""

from flask import jsonify, request

from routes.whisper import bp

_LIMITS = {"max_concurrent_whisper": (1, 16), "whisper_fallback_min_score": (0, 100)}
_SWITCHES = {"whisper_enabled", "whisper_auto_fallback"}


def _stored_number(key: str) -> int:
    from routes.whisper import _get_config

    low, high = _LIMITS[key]
    try:
        value = int(_get_config(key, str(low)))
    except (TypeError, ValueError):
        return low
    return min(high, max(low, value))


def _stored_switch(key: str) -> bool:
    from routes.whisper import _get_config

    return _get_config(key, "false").lower() in ("true", "1", "yes")


@bp.route("/config", methods=["GET"])
def get_whisper_config():
    """Get global Whisper config.
    ---
    get:
      security:
        - apiKeyAuth: []
      tags:
        - Whisper
      summary: Get global Whisper config
      description: Returns global Whisper configuration including enabled state, active backend, and concurrency limit.
      responses:
        200:
          description: Whisper config
          content:
            application/json:
              schema:
                type: object
                properties:
                  whisper_backend:
                    type: string
                  max_concurrent_whisper:
                    type: integer
                  whisper_enabled:
                    type: boolean
                  whisper_auto_fallback:
                    type: boolean
                    default: false
                  whisper_fallback_min_score:
                    type: integer
                    minimum: 0
                    maximum: 100
    """
    # Function-local import: tests monkey-patch routes.whisper._get_config.
    from routes.whisper import _get_config

    config = {
        "whisper_backend": _get_config("whisper_backend", "subgen"),
        **{key: _stored_number(key) for key in _LIMITS},
        **{key: _stored_switch(key) for key in _SWITCHES},
    }
    return jsonify(config)


@bp.route("/config", methods=["PUT"])
def save_whisper_config():
    """Save global Whisper config.

    Transcription and automatic fallback are separate switches. A score of
    zero limits automatic fallback to missing sources.
    ---
    put:
      security:
        - apiKeyAuth: []
      tags:
        - Whisper
      summary: Save global Whisper config
      description: Updates global Whisper configuration. Adjusts concurrency without dropping existing jobs.
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                whisper_backend:
                  type: string
                max_concurrent_whisper:
                  type: integer
                whisper_enabled:
                  type: boolean
                whisper_auto_fallback:
                  type: boolean
                whisper_fallback_min_score:
                  type: integer
                  minimum: 0
                  maximum: 100
      responses:
        200:
          description: Config saved
          content:
            application/json:
              schema:
                type: object
                properties:
                  success:
                    type: boolean
        400:
          description: No config data provided
    """
    from db.config import save_config_entries, save_config_entry
    from routes.whisper import _get_config, _reset_queue

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return jsonify(error="No configuration data provided"), 400

    # Validate the entire update first. Fractional numbers and booleans must
    # never silently turn into integer settings.
    values: dict[str, str] = {}
    for key in _LIMITS.keys() & data.keys():
        low, high = _LIMITS[key]
        value = data[key]
        if isinstance(value, str) and value.isdecimal() and len(value) <= 3:
            value = int(value)
        if type(value) is not int or not low <= value <= high:
            return jsonify(error=f"{key} must be an integer between {low} and {high}"), 400
        values[key] = str(value)
    for key in _SWITCHES & data.keys():
        value = data[key]
        if isinstance(value, str) and value.lower() in ("true", "false"):
            value = value.lower() == "true"
        if not isinstance(value, bool):
            return jsonify(error=f"{key} must be a boolean"), 400
        values[key] = "true" if value else "false"

    if "whisper_backend" in data or values.get("whisper_auto_fallback") == "true":
        from whisper import get_whisper_manager

        current = _get_config("whisper_backend", "subgen")
        name = data.get("whisper_backend", current)
        if not any(item["name"] == name for item in get_whisper_manager().get_all_backends()):
            return jsonify(error="Unknown Whisper backend"), 400
        if "whisper_backend" in data:
            values["whisper_backend"] = name
            if name != current:
                # Never silently transfer permission to another audio destination.
                values["whisper_auto_fallback"] = "false"

    if values.get("whisper_enabled") == "false":
        values["whisper_auto_fallback"] = "false"

    reset = "max_concurrent_whisper" in values and values["max_concurrent_whisper"] != _get_config(
        "max_concurrent_whisper", "1"
    )
    if len(values) == 1:
        save_config_entry(*next(iter(values.items())))
    elif values:
        save_config_entries(values)
    if reset:
        _reset_queue()

    return jsonify(success=True)
