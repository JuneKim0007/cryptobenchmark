"""The one duration formatter and the one last-error reading of a child's output."""
import pytest

from cryptobench.shared.log import stdout


@pytest.mark.parametrize("ms, shown", [(None, ""), (0, "0.0s"), (1250, "1.2s"), (61049, "61.0s")], ids=["none", "zero", "rounded", "minute"])
def test_seconds(ms, shown):
    assert stdout.seconds(ms) == shown


@pytest.mark.parametrize("text, fallback, starting, found", [
    ("one\ntwo\n\n", "x", "", "two"),
    ("", "exit 3", "", "exit 3"),
    (None, "exit 1", "", "exit 1"),
    ("a\nerror: first\nb\nerror: second\nc", "", "error", "error: second"),
    ("a\nb", "", "error", ""),
], ids=["last-line", "empty-fallback", "none-fallback", "last-error", "no-error"])
def test_last_error(text, fallback, starting, found):
    assert stdout.last_error(text, fallback, starting) == found
