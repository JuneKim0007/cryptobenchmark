from __future__ import annotations

from typing import Any, Callable, Protocol

from ....dto.decision import OutboxRecord
from ....dto.prompt import TaskPrompt
from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.errors.input_error import InputError


class Unreplayable(ValueError):
    """A record that does not apply to the state: a bad outbox when replayed, a validator's bug when just decided."""


class DecisionKind(Protocol):
    name: str

    def items(self) -> list:
        """Every item a record may name: the lookup list of projections and replay; a kind whose items can leave between
        runs also has gone(key), the stand-in for a record's item that left; a kind whose items' evidence can change has
        evidence_digest(item), the digest each record carries; a kind that can show less when over budget has
        narrowed(item, state), a TaskPrompt hiding only what gate C would refuse; a kind whose popped item can be broken
        has admit(item), gate B: every problem with it."""

    def pending(self) -> list:
        """The items to ask, a subset of items(); a kind that settles none in code returns items()."""

    def empty(self) -> Any: ...

    def label(self, item) -> str:
        """How the item is named in the errors file and progress lines."""

    def render(self, item, state) -> TaskPrompt: ...

    def check(self, item, text: str, state) -> tuple[dict | None, list[str]]:
        """Gate C: the decision as JSON when acceptable, else every problem."""

    def apply(self, state, item, record: OutboxRecord) -> None: ...

    def validate(self, state, records: list[OutboxRecord]) -> list[str]: ...

    def documents(self, state, records: list[OutboxRecord]) -> dict:
        """Each file the state makes, path to JSON document: the engine writes them, the replay rebuilds them."""


def admit_problems(kind: DecisionKind, item) -> list[str]:
    return kind.admit(item) if hasattr(kind, "admit") else []


def evidence_of(kind: DecisionKind, item) -> str | None:
    return kind.evidence_digest(item) if hasattr(kind, "evidence_digest") else None


def narrower_of(kind: DecisionKind, item, state) -> Callable[[], TaskPrompt] | None:
    return (lambda: kind.narrowed(item, state)) if hasattr(kind, "narrowed") else None


def item_of(kind: DecisionKind, by_key: dict, key: str):
    return by_key[key] if key in by_key or not hasattr(kind, "gone") else kind.gone(key)


def project(kind: DecisionKind, records: list[OutboxRecord]):
    by_key = {i.key: i for i in kind.items()}
    state = kind.empty()
    for r in records:
        try:
            kind.apply(state, item_of(kind, by_key, r.item), r)
        except Unreplayable as e:
            raise InputError(f"artifact_invalid: {e}") from e
    return state


def replay_problems(kind: DecisionKind, state, records: list[OutboxRecord]) -> list[str]:
    """The state is one version per committed record and equals the projection of the outbox."""
    noun = type(state).__name__.lower()
    problems = [] if state.version == len(records) else [
        f"{noun} version {state.version} is not the {len(records)} records committed"]
    try:
        # to_json: a saved state reloads with sorted lists the replay need not have
        if project(kind, records).to_json() != state.to_json():
            problems.append(f"{noun} differs from the replay of the outbox")
    except (KeyError, ValueError, TypeError) as e:
        problems.append(f"outbox does not replay: {e!r}")
    return problems


def rebuild_problems(kind: DecisionKind, records: list[OutboxRecord]) -> list[str]:
    """Each file the kind writes, rebuilt from the outbox, equals the file on disk byte for byte."""
    try:
        documents = kind.documents(project(kind, records), records)
    except (KeyError, ValueError, TypeError) as e:
        return [f"outbox does not rebuild: {e!r}"]
    return [f"{path.name} differs from the rebuild of the outbox, byte for byte" for path, doc in documents.items()
            if not path.is_file() or path.read_bytes() != json_text(doc).encode()]
