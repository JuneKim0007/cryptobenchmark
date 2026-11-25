"""Which settings file a command reads, what a path value in one means (Python's rule, and Kotlin's for the authored test set), and whether a location is one the system may wipe."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Iterable

from ..errors.input_error import InputError

TEMP_ROOTS = ("/tmp", "/var/tmp", "/var/folders")


def settings_file(named: Iterable[tuple[Path | str | None, str]], fallbacks: Iterable[Path] = ()) -> Path | None:
    """The first set (value, where) with ~ and ~user expanded, refused missing_file when it names no file; else the first fallback that is a file; else None."""
    for value, where in named:
        if value:
            try:
                path = Path(str(value)).expanduser()
            except RuntimeError:
                path = None
            if path is None or not path.is_file():
                raise InputError(f"missing_file: {value} ({where})")
            return path.resolve()
    return next((fallback.resolve() for fallback in fallbacks if fallback.is_file()), None)


def against(settings_file: Path | str, value: Path | str) -> Path:
    """A path value of a settings file: ~ expanded, joined to the file's folder, resolved."""
    return (Path(settings_file).parent / Path(str(value)).expanduser()).resolve()


def beside(settings_file: Path | str, value: Path | str) -> Path:
    """Kotlin Beside.authored: an absolute value stands, else it joins the file's absolute folder; no ~, nothing resolved."""
    named = Path(str(value))
    return named if named.is_absolute() else Path(settings_file).absolute().parent / named


def in_temp(path: Path | str) -> bool:
    real = Path(path).resolve()
    return any(real.is_relative_to(Path(root).resolve()) for root in (*TEMP_ROOTS, tempfile.gettempdir()))
