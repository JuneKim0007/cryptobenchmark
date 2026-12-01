from __future__ import annotations

from pathlib import Path

from cryptobench.shared.document.write import write_text


def write_text_making_parents(path: Path, text: str) -> Path:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return write_text(path, text)
