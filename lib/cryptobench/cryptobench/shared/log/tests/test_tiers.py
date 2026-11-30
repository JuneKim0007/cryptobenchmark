"""A line's tier: a failure line very_important, a code its kind's unless codes.yaml writes one, an uncoded line important, progress decorative."""
import pytest

from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.log import tiers
from cryptobench.shared.log.levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO, CRYPTO_NOTICE, KINDS

VI, I = tiers.VERY_IMPORTANT, tiers.IMPORTANT
TIER = {"kind-level": lambda code, _level: KINDS[codes()[code]["kind"]][0], "line": tiers.of_line, "code": lambda code, _level: tiers.tier_of(code), "progress": lambda _code, level: tiers.progress(level)}


@pytest.mark.parametrize("form, code, level, tier", [
    ("line", "check_ok", CRYPTO_ERROR, VI), ("line", None, CRYPTO_DEBUG, I), ("line", "prose", CRYPTO_INFO, I),
    ("line", "short_window", CRYPTO_NOTICE, VI),
    ("progress", None, CRYPTO_INFO, tiers.SLIGHTLY_DECORATIVE), ("progress", None, CRYPTO_DEBUG, tiers.DECORATIVE),
    ("code", "case_failed", None, VI), ("code", "output_kept", None, VI), ("code", "short_window", None, VI), ("code", "run_superseded", None, I),
    ("code", "case_skipped", None, VI), ("code", "check_ok", None, I), ("code", "worker_started", None, I),
    ("kind-level", "worker_started", None, CRYPTO_DEBUG),
], ids=["error-line", "uncoded-debug", "unknown-word", "notice-very-important", "progress-info", "progress-debug", "case_failed",
        "output_kept", "short_window", "run_superseded", "case_skipped", "check_ok", "debug-kind-written-important",
        "its-kind-is-debug"])
def test_line_tier(form, code, level, tier):
    assert TIER[form](code, level) == tier
