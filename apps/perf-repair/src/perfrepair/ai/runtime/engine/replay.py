"""The one replay of an outbox: project(), the state its records make; state_problems() and rebuild_problems(), a kept state and its
files checked against that replay; written_problems(), each file a kind wrote read back."""
from __future__ import annotations

from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.errors.input_error import InputError
from ....dto.decision import OutboxRecord
from .kind import Unreplayable

# what a gone(key) returns when the record of an item that left adds nothing
SKIP = object()
CAUGHT = (InputError, KeyError, TypeError, ValueError)


def key_of(kind, item) -> str:
    return kind.key(item) if hasattr(kind, "key") else item.key


def current(kind, record: OutboxRecord, item) -> bool:
    """Whether the record still decides the item: it was decided on the item's evidence (none for a kind that has no evidence)."""
    return record.evidence == (kind.evidence(item) if hasattr(kind, "evidence") else None)


def history(_key: str):
    """gone() of a kind whose record of an item that left is history: it adds nothing."""
    return SKIP


def item_of(kind, by_key: dict, key: str):
    if key in by_key:
        return by_key[key]
    if not hasattr(kind, "gone"):
        raise Unreplayable(f"record of {key}: its item is gone")
    return kind.gone(key)


def project(kind, records: list[OutboxRecord], items: list | None = None):
    """kind.empty() with every current record applied in order; a record that does not apply is artifact_invalid."""
    by_key = {key_of(kind, i): i for i in (kind.items() if items is None else items)}
    state = kind.empty()
    for r in records:
        try:
            item = item_of(kind, by_key, r.item)
            if item is not SKIP and current(kind, r, item):
                kind.apply(state, item, r)
        except Unreplayable as e:
            raise InputError(f"artifact_invalid: {e}") from e
    return state


def state_problems(kind, state, records: list[OutboxRecord]) -> list[str]:
    """The state is one version per committed record, where it counts them, and equals the projection of the outbox."""
    noun = type(state).__name__.lower()
    problems = [] if getattr(state, "version", len(records)) == len(records) else [
        f"{noun} version {state.version} is not the {len(records)} records committed"]
    try:
        # to_json: a saved state reloads with sorted lists the replay need not have
        if project(kind, records).to_json() != state.to_json():
            problems.append(f"{noun} differs from the replay of the outbox")
    except CAUGHT as e:
        problems.append(f"outbox does not replay: {e!r}")
    return problems


def rebuild_problems(kind, records: list[OutboxRecord]) -> list[str]:
    """Each file the kind writes, rebuilt from the outbox, equals the file on disk byte for byte."""
    try:
        documents = kind.documents(project(kind, records), records)
    except CAUGHT as e:
        return [f"outbox does not rebuild: {e!r}"]
    return [f"{path.name} differs from the rebuild of the outbox, byte for byte" for path, doc in documents.items()
            if not path.is_file() or path.read_bytes() != json_text(doc).encode()]


def written_problems(kind) -> list[str]:
    """Each file the kind writes, read back through its document_problems."""
    problems = []
    for path in kind.documents(kind.empty(), []):
        try:
            problems += kind.document_problems(read_json(path))
        except CAUGHT as e:
            problems.append(f"{path.name} does not parse: {e}")
    return problems
