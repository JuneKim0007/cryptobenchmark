from __future__ import annotations

from typing import Any, Protocol

from ....dto.decision import OutboxRecord
from ....dto.prompt import TaskPrompt


class Unreplayable(ValueError):
    """A record that does not apply to the state: a bad outbox when replayed, a validator's bug when just decided."""


class DecisionKind(Protocol):
    name: str

    def items(self) -> list:
        """Every item a record may name: the lookup list of projections and replay; a kind whose items can leave between
        runs also has gone(key), the stand-in for a record's item that left; a kind that can show less when over budget has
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
