"""The provider → engine type → key → entry tree of effective.yaml, inventory.yaml and guide.yaml, a missing or null branch read as empty;
effective_view keeps its own walk until c10."""
from __future__ import annotations

from typing import Iterator


def entries(document: dict, section: str = "providers") -> Iterator[tuple[str, str, str, object]]:
    """(provider, engine type, key, entry) in document order."""
    for provider, types in (document.get(section) or {}).items():
        for engine_type, keys in (types or {}).items():
            for key, entry in (keys or {}).items():
                yield provider, engine_type, key, entry


def keys(document: dict, provider: str, engine_type: str, section: str = "providers") -> dict:
    """One engine type's key → entry map; empty when the tree has no such branch."""
    return (((document.get(section) or {}).get(provider) or {}).get(engine_type)) or {}


def not_runnable(entry) -> bool:
    """An inventory verdict the trial could not run."""
    return isinstance(entry, dict) and entry.get("runs") is False
