"""Tests for genericised widget collectors — Task 12."""
import pytest


def test_timers_filters_by_widget_config():
    from llamawatch.collectors.timers import collect

    result = collect(config={}, widget_config={"filter_timers": ["nonexistent.timer"]})
    assert isinstance(result, dict)
    # Either 'timers' key present (filtered list) or empty dict
    timers_val = result.get("timers", [])
    assert isinstance(timers_val, list)
    # nonexistent.timer should not be in results
    names = [t.get("name") for t in timers_val]
    assert "nonexistent" not in names

