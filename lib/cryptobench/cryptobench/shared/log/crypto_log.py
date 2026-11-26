"""CryptoLog: crypto_log(), the one call that logs a line, on a log object that carries its context (target, suite, pass, process); a derived log adds
context. One record: the tty, run.log and events.jsonl each render it."""
from __future__ import annotations

from typing import Callable

from cryptobench.shared.errors.coded import code_in
from .emit import LOGGER, emit
from .event import LOG
from .levels import CRYPTO_DEBUG, CRYPTO_INFO, level_of, name_of
from . import tty  # noqa: F401  the tty target, installed on import

CONTEXT = ("target", "suite", "pass", "process")


def coded_parts(text: str) -> tuple[str | None, str]:
    """`code: detail` as (code, detail); text in any other shape is (None, text)."""
    code = code_in(text)
    return (code, text[len(code) + 2:]) if code and text.startswith(f"{code}: ") else (None, text)


def said_code(code: str | None, detail: str) -> str | None:
    """A record's code as its line shows it: none when the detail already starts with it (a line logged without a code keeps the word it starts with)."""
    return None if code is None or detail.startswith(f"{code}:") else code


def tty_text(code: str | None, subject: str | None, detail: str) -> str:
    return ": ".join(part for part in (subject, code, detail) if part)


def file_text(code: str | None, subject: str | None, detail: str) -> str:
    return ": ".join(part for part in (code, subject, detail) if part)


class CryptoLog:

    def __init__(self, context: tuple[tuple[str, str], ...] = ()):
        self.context = context

    def derive(self, **more: str | None) -> "CryptoLog":
        unknown = set(more) - set(CONTEXT)
        if unknown:
            raise ValueError(f"log context {sorted(unknown)}: only {', '.join(CONTEXT)}")
        added = tuple((key, str(value)) for key, value in more.items() if value is not None)
        return CryptoLog(tuple(sorted(dict(self.context + added).items(), key=lambda kv: CONTEXT.index(kv[0]))))

    @property
    def subject(self) -> str | None:
        return " ".join(value for _, value in self.context) or None

    def crypto_log(self, level: int | None, code: str | None, detail: str, *, problems: list | None = None, event: str = LOG,
                   stage: str = "log", step: str | None = None, data: dict | None = None) -> None:
        """level None: the code's kind decides it; problems: the run's list, which gets the line whatever the thresholds."""
        if level is None:
            if code is None:
                raise ValueError("a crypto_log line without a code names its level")
            level = level_of(code)
        if problems is not None:
            problems.append(file_text(code, self.subject, detail))
        if not LOGGER.isEnabledFor(level):
            return
        name = name_of(level)
        emit(stage, step or name, event, item=self.subject, outcome=name, detail=detail, level=level,
             data={"code": code or code_in(detail), **(data or {})}, line=tty_text(code, self.subject, detail))

    def echo(self, level: int = CRYPTO_INFO) -> Callable[[str], None]:
        """crypto_log bound to a level, for a step that takes its line printer as an argument."""
        return lambda text: self.crypto_log(level, None, text)


process_log = CryptoLog()
# the line printers a step takes as its echo argument: shown by default, or kept for run.log alone
INFO_LINE, DEBUG_LINE = process_log.echo(CRYPTO_INFO), process_log.echo(CRYPTO_DEBUG)
