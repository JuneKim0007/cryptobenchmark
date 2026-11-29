"""CryptoLog: crypto_log(), the one call that logs a line, on a log object that carries its context (target, suite, pass, process); a derived log adds
context. One record: the tty, crypto.log, events.jsonl and a bound problems list each take it by its level and tier. The forms: coded() a line that
goes on, adopt() a child's line, data() a line readers parse, progress() a terminal-only line."""
from __future__ import annotations

from typing import Callable

from cryptobench.shared.errors.coded import code_in
from .emit import emit
from .event import LOG
from .levels import CRYPTO_DEBUG, CRYPTO_INFO, CRYPTO_WARN, going_on, known_level, level_of, name_of
from .stdout import label, level_in, line
from .tiers import CORE, of_line, progress
from .tty import answer, wanted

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

    def crypto_log(self, level: int | None, code: str | None, detail: str, *, event: str = LOG, stage: str = "log", step: str | None = None,
                   data: dict | None = None, tier: str | None = None, shown: bool = False) -> None:
        """level None: the code's kind decides it; tier None: tiers.of_line; shown: the line is already on the terminal."""
        if level is None:
            if code is None:
                raise ValueError("a crypto_log line without a code names its level")
            level = level_of(code)
        if not wanted(level):
            return
        name, said = name_of(level), code or code_in(detail)
        emit(stage, step or name, event, item=self.subject, outcome=name, detail=detail, level=level, data={"code": said, **(data or {})},
             line=tty_text(code, self.subject, detail), tier=tier or of_line(said, level), shown=shown)

    def coded(self, text: str) -> None:
        """A `code: detail` line the run goes on after: its code's kind capped at warn; text without a known code at warn."""
        code, detail = coded_parts(text)
        level = known_level(code)
        self.crypto_log(CRYPTO_WARN if level is None else going_on(level), code, detail)

    def adopt(self, output: str) -> None:
        """Each line a child printed: its code's kind, else its label's level, else info, capped at warn (the child's failure is its own line)."""
        for text in filter(str.strip, output.splitlines()):
            labelled, rest = level_in(text)
            code, detail = coded_parts(rest)
            kind = known_level(code)
            level = kind if kind is not None else CRYPTO_INFO if labelled is None else labelled
            self.crypto_log(going_on(level), code if kind is not None else None, detail if kind is not None else rest)

    def data(self, name: str, value) -> None:
        """A `<label><value>` line other programs read from stdout: printed whatever the threshold, and kept."""
        text = line(name, value)
        answer(text)
        self.crypto_log(CRYPTO_INFO, None, text, tier=CORE, shown=True)

    def progress(self, name: str, text: str, level: int = CRYPTO_INFO) -> None:
        """`<name>:` padded, then text: on the terminal at its level, never stored (a data file holds what it says)."""
        self.crypto_log(level, None, line(label(name), text), tier=progress(level))

    def echo(self, level: int = CRYPTO_INFO) -> Callable[[str], None]:
        """crypto_log bound to a level, for a step that takes its line printer as an argument."""
        return lambda text: self.crypto_log(level, None, text)


process_log = CryptoLog()
# the line printers a step takes as its echo argument: shown by default, or kept for crypto.log alone
INFO_LINE, DEBUG_LINE = process_log.echo(CRYPTO_INFO), process_log.echo(CRYPTO_DEBUG)
