"""The reader of <device>/primitives.tsv."""
from __future__ import annotations

from pathlib import Path

from cryptobench.shared.paths import RunTree
from cryptobench.shared.document.document import REFUSED
from ...dto.primitives import PrimitivesTable


def read_primitives(device: Path, missing=REFUSED) -> PrimitivesTable:
    path = RunTree(device).primitives
    if missing is not REFUSED and not path.is_file():
        return missing
    return PrimitivesTable.from_tsv(Path(path).read_text())
