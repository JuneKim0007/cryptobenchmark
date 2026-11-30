"""The five log levels on stdlib logging, their names, the five retention tiers' names, and KINDS: each kind's level and tier, the one
table a coded line's level and tier come from; a line that goes on is capped at warn, so error is the failure line alone."""
from __future__ import annotations

import logging

from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.errors.input_error import InputError

CRYPTO_DEBUG, CRYPTO_INFO, CRYPTO_NOTICE, CRYPTO_WARN, CRYPTO_ERROR = logging.DEBUG, logging.INFO, 25, logging.WARNING, logging.ERROR
logging.addLevelName(CRYPTO_NOTICE, "NOTICE")
NAMES = {CRYPTO_DEBUG: "debug", CRYPTO_INFO: "info", CRYPTO_NOTICE: "notice", CRYPTO_WARN: "warn", CRYPTO_ERROR: "error"}
BY_NAME = {name: level for level, name in NAMES.items()}
CORE, VERY_IMPORTANT, IMPORTANT, SLIGHTLY_DECORATIVE, DECORATIVE = (
    "core", "very_important", "important", "slightly_decorative", "decorative")
KINDS = {"error": (CRYPTO_ERROR, VERY_IMPORTANT), "warning": (CRYPTO_WARN, VERY_IMPORTANT), "notice": (CRYPTO_NOTICE, IMPORTANT),
         "outcome": (CRYPTO_INFO, IMPORTANT), "debug": (CRYPTO_DEBUG, IMPORTANT)}


def name_of(level: int) -> str:
    """The name of the highest level at or below level: CRITICAL is error, anything below DEBUG debug."""
    return NAMES[max((known for known in NAMES if known <= level), default=CRYPTO_DEBUG)]


def named(text: str, source: str) -> int:
    if text not in BY_NAME:
        raise InputError(f"log_level_invalid: {source}: {text!r} is not one of {', '.join(BY_NAME)}")
    return BY_NAME[text]


def known_level(code: str | None) -> int | None:
    entry = codes().get(code) if code else None
    return KINDS[entry["kind"]][0] if entry else None


def level_of(code: str) -> int:
    """A code codes.yaml lacks is a bug: tools/tests/test_error_codes.py keeps every written code in it."""
    level = known_level(code)
    if level is None:
        raise KeyError(f"{code}: not in codes.yaml, so it has no level")
    return level


def going_on(level: int) -> int:
    return min(level, CRYPTO_WARN)
