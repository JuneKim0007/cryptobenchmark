"""A file that may be absent: read when it exists, else the caller's value."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")


def optional(path: Path | str | None, read: Callable[[Path], T], absent: T) -> T:
    return read(Path(path)) if path is not None and Path(path).is_file() else absent
