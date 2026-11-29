"""The glossary, codes.yaml: every code once with its kind, its exit class, and its default action where a reader resolves it;
Code: a code's stops.<code> entry, its default action, the actions `stops.<code>` may choose (none: fixed), exit code,
next step and why."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from importlib import resources
import signal

import yaml

STOP = "stop"
FAILED, USAGE, INTERRUPTED = "failed", "usage", "interrupted"
# sysexits.h, except usage: the argument parser's 2; interrupted is 128 + the signal's number
EXITS = {"ok": 0, FAILED: 1, USAGE: 2, "data": 65, "no_input": 66, "device": 69, "bug": 70, "cannot_create": 73, "busy": 75,
         "config": 78}
CLASSES = (*EXITS, INTERRUPTED)


@dataclass(frozen=True)
class Code:
    code: str
    action: str
    next: str
    allowed: tuple[str, ...]
    exit: int
    why: str

    @property
    def fixed(self) -> bool:
        return not self.allowed


@cache
def codes() -> dict[str, dict]:
    """Each code's entry, in the file's order."""
    return yaml.safe_load(resources.files(__package__).joinpath("codes.yaml").read_text(encoding="utf-8"))["codes"]


def class_of(code: str | None) -> str:
    """A code's exit class; a code without one, or no code, is failed."""
    return codes().get(code or "", {}).get("class", FAILED)


def exit_of(code: str | None, signum: int = signal.SIGINT) -> int:
    found = class_of(code)
    return 128 + int(signum) if found == INTERRUPTED else EXITS[found]


def stops() -> tuple[Code, ...]:
    """The codes perf-repair's stops.<code> addresses, in the file's order."""
    return tuple(Code(name, e["default"], s["next"], tuple(s["settable"]), exit_of(name), s["why"])
                 for name, e in codes().items() if (s := e.get("stops")))
