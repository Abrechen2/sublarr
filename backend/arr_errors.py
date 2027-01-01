"""Tell "Sonarr/Radarr did not answer" apart from "it does not know this id".

The clients answer None for both, which most background jobs rely on. A route
that turns None into 404 told users that an existing episode was gone while
their Sonarr was down. Inside ``outages_raise()`` the clients raise
``ArrUnavailableError`` (503) for everything but a real 404.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from error_handler import SublarrError

_RAISE: ContextVar[bool] = ContextVar("arr_outages_raise", default=False)


class ArrUnavailableError(SublarrError):
    """Sonarr or Radarr could not be asked."""

    code = "ARR_001"
    http_status = 503

    def __init__(self, service: str) -> None:
        super().__init__(
            f"{service} is not reachable",
            troubleshooting=f"Check that {service} is running and its URL and API key are correct.",
        )


@contextmanager
def outages_raise() -> Iterator[None]:
    """Let client calls in this block raise instead of answering None for an outage."""
    token = _RAISE.set(True)
    try:
        yield
    finally:
        _RAISE.reset(token)


def report_outage(service: str) -> None:
    """Called by the clients before they answer None for a request that failed."""
    if _RAISE.get():
        raise ArrUnavailableError(service)
