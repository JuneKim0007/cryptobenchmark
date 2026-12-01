"""A document read whole by its suffix, and refused unless its schemaVersion is one its kind accepts."""
from __future__ import annotations

from pathlib import Path

from cryptobench.shared.document.document import REFUSED, DocumentKind, read_json, read_yaml


def read_document(path: Path, missing=REFUSED) -> dict:
    return read_json(path, missing=missing) if Path(path).suffix == ".json" else read_yaml(path, missing=missing)


def read_versioned(kind: DocumentKind, path: Path, missing=REFUSED) -> dict:
    """The document at path, refused with kind's InputError unless its schemaVersion is one kind accepts; missing as read_yaml's."""
    document = read_document(path, missing)
    return document if document is missing else kind.check(document, path)
