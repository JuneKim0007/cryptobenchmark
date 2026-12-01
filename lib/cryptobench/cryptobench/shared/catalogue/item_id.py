"""An item's qualified id, engine type|name|provider, and its parts."""
from __future__ import annotations

SEPARATOR = "|"


def qualified(engine_type: str, name: str, provider: str) -> str:
    return SEPARATOR.join((engine_type, name, provider))


def parse_qualified(text: str) -> tuple[str, str, str]:
    engine_type, name, provider = text.split(SEPARATOR)
    return engine_type, name, provider


def provider_of(item: str) -> str:
    return parse_qualified(item)[2]


def algorithm_of(item: str) -> str:
    return parse_qualified(item)[1]
