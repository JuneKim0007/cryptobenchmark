"""--outcome: the one schema of how a child command ended, {schemaVersion, exit, code, detail} and its command's fields; write() and read()."""
from __future__ import annotations

from pathlib import Path

from cryptobench.shared.document.document import DocumentKind, read_json
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.errors.glossary import exit_of
from .ending import BUG_CODE, FAILED, INTERRUPTED, OK, Ending
from .interrupt import signal_of

KIND = DocumentKind("outcome", 1)
# a file whose deviceDone holds must say where
DONE_NAMES = ("device", "run")


def write(path: Path, ending: Ending, fields: dict) -> None:
    write_json(path, {"schemaVersion": KIND.version, "exit": ending.exit, "code": ending.code, "detail": ending.detail, **fields})


def kind_of(code: str | None, exit: int) -> str:
    """A file's code read back: a signal in the real exit outranks it."""
    if signal_of(exit) or code == INTERRUPTED:
        return INTERRUPTED
    if code == BUG_CODE:
        return BUG_CODE
    return OK if code is None and exit == 0 else FAILED


def exited(exit: int) -> Ending:
    """A child's ending from its exit alone: a signal, a bug, else a failure, where 0 is 1 (the child failed to report)."""
    kind = INTERRUPTED if signal_of(exit) else BUG_CODE if exit == exit_of(BUG_CODE) else FAILED
    return Ending(kind, None, "", exit=exit or 1)


def read(path: Path, exit: int) -> tuple[Ending, dict]:
    """The ending at path with the child's real exit, and its fields; no file: the exit alone, where 0 is 1 (the child failed to report)."""
    doc = read_json(path, missing=None)
    if doc is None:
        return exited(exit), {}
    KIND.check(doc, path)
    if doc.get("deviceDone"):
        for name in DONE_NAMES:
            if not doc.get(name):
                raise KIND.error(f"missing_field: {Path(path).name}: {name}", path, name)
    fields = {k: v for k, v in doc.items() if k not in ("schemaVersion", "exit", "code", "detail")}
    return Ending(kind_of(doc.get("code"), exit), doc.get("code"), doc.get("detail", ""), exit=exit), fields
