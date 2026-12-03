"""The reader of <device>/primitives.tsv."""
from __future__ import annotations

from pathlib import Path

from cryptobench.shared.paths import RunTree
from cryptobench.shared.document.document import REFUSED
from cryptobench.shared.errors.input_error import InputError
from ...dto.primitives import PrimitivesTable


def read_primitives(device: Path, missing=REFUSED) -> PrimitivesTable:
    path = RunTree(device).primitives
    if missing is not REFUSED and not path.is_file():
        return missing
    text = Path(path).read_text()
    try:
        return PrimitivesTable.from_tsv(text)
    except InputError:
        raise
    except ValueError as e:
        raise InputError(f"artifact_invalid: {path}: {e}") from None
