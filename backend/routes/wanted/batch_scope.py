"""Shared request and dispatch guards for wanted batches."""

import logging

from flask import abort, jsonify, request

from routes._instance import SERIES, validated_instance

logger = logging.getLogger(__name__)


def _invalid(error: str):
    response = jsonify(error=error, status="invalid_request")
    response.status_code = 400
    abort(response)


def batch_scope(*fields: str) -> dict:
    """An omitted scope means all. Never widen a malformed selection to all."""
    data = request.get_json(force=True, silent=True) if request.get_data() else {}
    if not isinstance(data, dict) or data.keys() - {"series_id", "instance", *fields}:
        _invalid("Invalid batch request")
    selectors = data.keys() & {"item_ids", "series_id", "series_ids"}
    if len(selectors) > 1:
        _invalid("Supply only one batch selection")
    for key in selectors:
        ids = [data[key]] if key == "series_id" else data[key]
        if not isinstance(ids, list) or not ids:
            _invalid("No items provided")
        if any(
            type(i) is not int or i == 0 or abs(i) > 2**31 - 1 or (key == "item_ids" and i < 0)
            for i in ids
        ):
            _invalid("Invalid ID in batch selection")
        if key != "series_id":
            data[key] = list(dict.fromkeys(ids))
    if "auto_translate" in data and not isinstance(data["auto_translate"], bool):
        _invalid("auto_translate must be a boolean")
    instance = data.get("instance")
    if instance is not None and (
        not isinstance(instance, str)
        or not selectors.intersection({"series_id", "series_ids"})
        or not validated_instance(SERIES, instance)
    ):
        _invalid("Invalid series instance")
    return data


def dispatch_batch(state, lock, submit, *args):
    """Release the synchronous reservation if a worker cannot start."""
    try:
        submit(*args)
    except Exception:
        with lock:
            state["running"] = False
        logger.exception("Could not start wanted batch")
        abort(503, description="Batch worker unavailable")
