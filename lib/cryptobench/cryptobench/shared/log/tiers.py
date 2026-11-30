"""The five retention tiers: a code's tier its codes.yaml `tier:`, else its kind's (levels.KINDS); an uncoded line's from its form; the
stored tiers reach crypto.log and events.jsonl whatever the verbosity, very_important also the run's problems."""
from __future__ import annotations

from cryptobench.shared.errors.glossary import codes
from .levels import CORE, CRYPTO_ERROR, CRYPTO_INFO, DECORATIVE, IMPORTANT, KINDS, SLIGHTLY_DECORATIVE, VERY_IMPORTANT

STORED = frozenset({CORE, VERY_IMPORTANT, IMPORTANT})
# what the terminal still shows once the log files failed
LAST_COPY = frozenset({CORE, VERY_IMPORTANT})
TIERS = (CORE, VERY_IMPORTANT, IMPORTANT, SLIGHTLY_DECORATIVE, DECORATIVE)
TIER_ATTR = "cryptobench_tier"


def tier_of(code: str) -> str:
    """A code codes.yaml lacks is a bug, as for its level."""
    entry = codes()[code]
    return entry.get("tier") or KINDS[entry["kind"]][1]


def of_line(code: str | None, level: int) -> str:
    """A logged line: the failure line very_important, a known code's tier, else important (an uncoded line is kept)."""
    if level >= CRYPTO_ERROR:
        return VERY_IMPORTANT
    return tier_of(code) if code in codes() else IMPORTANT


def progress(level: int) -> str:
    """A terminal-only progress line, the one opt-in form that is never stored."""
    return SLIGHTLY_DECORATIVE if level >= CRYPTO_INFO else DECORATIVE
