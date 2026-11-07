"""Stuck model output ("////...") must not end up as a report section."""
from llamawatch.research.pipeline import _degenerate


def test_degenerate_catches_stuck_output():
    assert _degenerate("/" * 200)
    assert _degenerate("")
    assert _degenerate("ab" * 60)


def test_degenerate_keeps_real_text():
    assert not _degenerate("Heat pumps cost about £900 a year to run [1].")
    assert not _degenerate("| a | b |\n|---|---|\n| 1 | 2 |")
    assert not _degenerate("Running costs are close.\n\n" + "-" * 120 + "\n\nGas wins on cheap tariffs, heat pumps on Cosy Octopus [2].")
