"""Probe gate vocabulary for ``wanted_items.probe_state`` / ``probe_reason``."""

PROBE_VERIFIED = "verified"  # probed, a genuine gap
PROBE_ANALYZING = "analyzing"  # not probed yet
PROBE_UNANALYZABLE = "unanalyzable"  # probe failed or container unsupported
# Filter / summary key for rows whose column is NULL; never stored.
PROBE_UNCLASSIFIED = "unclassified"

STORED_PROBE_STATES = (PROBE_VERIFIED, PROBE_ANALYZING, PROBE_UNANALYZABLE)
PROBE_STATES = (*STORED_PROBE_STATES, PROBE_UNCLASSIFIED)

REASON_PROBE_FAILED = "probe_failed"
REASON_UNSUPPORTED_CONTAINER = "unsupported_container"
REASON_FILE_MISSING = "file_missing"
