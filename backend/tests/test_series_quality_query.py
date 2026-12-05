"""The per-series quality query runs on a real database (it carried a Python comment inside the SQL)."""

from __future__ import annotations


def test_series_quality_query_executes(app_ctx):
    from db.statistics import get_series_quality

    assert get_series_quality() == []
