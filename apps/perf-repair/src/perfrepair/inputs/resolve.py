"""One input from an ordered chain of sources: an unset value falls through; a set one that fails follows its policy."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterable

from cryptobench.shared.errors.input_error import InputError as CodedInputError
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.levels import CRYPTO_INFO, CRYPTO_WARN
from .check import Invalid

CLI = "cli"


class Need(Enum):
    REQUIRED = "required"
    DEFAULT = "default"
    OPTIONAL = "optional"


class OnInvalid(Enum):
    USE_DEFAULT = "use the default"
    ERROR = "error"


class InputError(CodedInputError):
    """dto/coded.py's InputError built from its code and detail; the message and `.code` are the same."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}", detail=detail)
        self.code = code


@dataclass(frozen=True)
class Candidate:
    value: Any
    source: str
    explicit: bool = True
    note: str = ""


@dataclass(frozen=True)
class Resolved:
    value: Any
    source: str


def _log(name: str, code: str, source: str, text: str) -> None:
    process_log.crypto_log(CRYPTO_INFO, None, f"{name}: {text}", data={"code": code, "input": name, "source": source})


def unknown_key(where: str, known: Iterable[Any], origin: str) -> None:
    process_log.crypto_log(CRYPTO_WARN, "unknown_key", f"{where}, known {list(known)} ({origin})", data={"input": where, "source": origin})


def _bad_value(name: str, c: Candidate, expected: str, candidates: list[Candidate], on_invalid: OnInvalid) -> Candidate | None:
    if on_invalid is OnInvalid.ERROR or c.source == CLI or not c.explicit:
        raise InputError("invalid", f"{name} {c.value}, {expected} ({c.source})") from None
    default = next((d for d in candidates if not d.explicit and d.value is not None), None)
    using = f"using the default {default.value}" if default else "ignored"
    process_log.crypto_log(CRYPTO_WARN, "invalid", f"{name} {c.value}, {expected}; {using} ({c.source})", data={"input": name, "source": c.source})
    return default


def choose(name: str, candidates: Iterable[Candidate], check: Callable[[str, Any], None],
           on_invalid: OnInvalid) -> Candidate | None:
    """The first set candidate. A bad flag or an ERROR row raises; a bad file or environment value warns and takes the default."""
    candidates = list(candidates)
    for c in candidates:
        if c.value is None:
            continue
        try:
            check(name, c.value)
        except Invalid as e:
            return _bad_value(name, c, e.expected, candidates, on_invalid)
        return c
    return None


def resolve(name: str, candidates: Iterable[Candidate], load: Callable[[Any], Any], need: Need) -> Resolved:
    candidates = list(candidates)
    for c in candidates:
        if c.value is None:
            continue
        try:
            loaded = load(c.value)
        except OSError as e:
            if c.explicit:
                raise InputError("missing_file", f"{name}: {c.value} ({c.source}): {e.strerror or e}") from None
            continue
        if not c.explicit:
            _log(name, "default", c.source, f"{c.source} {c.note}".rstrip())
        return Resolved(loaded, c.source)
    tried = ", ".join(c.source for c in candidates) or "no source"
    if need is Need.OPTIONAL:
        _log(name, "not_found", "none", f"not found ({tried}); skipped")
        return Resolved(None, "none")
    raise InputError("missing_input", f"{name}: nothing found ({tried})")
