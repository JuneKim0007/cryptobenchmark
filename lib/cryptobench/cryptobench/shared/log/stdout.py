"""The terminal rendering: a label padded to one column, the level labels, and the labelled lines other programs read from a run's output."""
from __future__ import annotations

from .levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_NOTICE, CRYPTO_WARN, known_level
from cryptobench.shared.errors.coded import code_in

WIDTH = 11
# a debug line is labelled, so a parent that relays a child's lines tells it from info
ERROR, WARNING, NOTICE, DEBUG = "error: ", "warning: ", "notice: ", "debug: "
LEVEL_LABELS = {CRYPTO_ERROR: ERROR, CRYPTO_WARN: WARNING, CRYPTO_NOTICE: NOTICE, CRYPTO_DEBUG: DEBUG}


def label(name: str) -> str:
    return f"{name}:".ljust(WIDTH)


RESULTS, WROTE, IDENTITY, TOOK = (label(name) for name in ("results", "wrote", "identity", "took"))


def line(label: str, value) -> str:
    return f"{label}{value}"


def last(label: str, lines) -> str | None:
    """The value of the last line that starts with label, None without one."""
    found = [text[len(label):].strip() for text in lines if text.startswith(label)]
    return found[-1] if found else None


def seconds(ms) -> str:
    """A duration in ms as `<s>s` to a tenth; '' for none."""
    return "" if ms is None else f"{ms / 1000:.1f}s"


def last_error(text: str, fallback: str = "", starting: str = "") -> str:
    """A child's last non-empty line (one starting with starting, when given), else fallback."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip().startswith(starting) and line.strip()]
    return lines[-1] if lines else fallback


def tty_line(level: int, text: str) -> str:
    return LEVEL_LABELS.get(level, "") + text


def level_in(text: str) -> tuple[int | None, str]:
    """A printed line's level and its text after the level label: the label's level, else its code's kind; None for text with neither."""
    for level, prefix in LEVEL_LABELS.items():
        if text.startswith(prefix):
            return level, text[len(prefix):]
    return known_level(code_in(text)), text
