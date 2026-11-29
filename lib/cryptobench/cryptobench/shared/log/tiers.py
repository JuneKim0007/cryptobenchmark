"""The five retention tiers: a code's tier from its kind and the exceptions below, an uncoded line's from its form; the stored tiers reach
crypto.log and events.jsonl whatever the verbosity, very_important also the run's problems."""
from __future__ import annotations

from cryptobench.shared.errors.glossary import codes
from .levels import CRYPTO_ERROR, CRYPTO_INFO

CORE, VERY_IMPORTANT, IMPORTANT, SLIGHTLY_DECORATIVE, DECORATIVE = (
    "core", "very_important", "important", "slightly_decorative", "decorative")
STORED = frozenset({CORE, VERY_IMPORTANT, IMPORTANT})
# what the terminal still shows once the log files failed
LAST_COPY = frozenset({CORE, VERY_IMPORTANT})
KIND_TIERS = {"error": VERY_IMPORTANT, "warning": VERY_IMPORTANT, "notice": IMPORTANT, "outcome": IMPORTANT, "debug": IMPORTANT}
# a notice or outcome that says a number is excluded, degraded or untrustworthy
VERY_IMPORTANT_CODES = frozenset({
    "allocation_runs_changed", "bench_failed", "block_unverified", "boot_changed", "case_missing", "cpu_pin_failed", "energy_failed",
    "energy_not_joined", "files_differ", "idle_span_short", "idle_start_only", "identity_changed", "interop_unverified", "log_dropped",
    "miscalibrated", "no_data", "no_metrics", "not_converted", "not_merged", "partial_manifest_failed", "result_mismatch", "runtime_differs",
    "sample_count", "setup_drift", "setup_rerun", "setup_unchecked", "short_window", "suppress_errors_by_kind", "warmup_failed",
    "warmup_skipped", "temperature_unpollable", "energy_pass_skipped", "energy_case_invalid", "energy_case_flagged",
    "case_skipped", "all_cases_skipped", "not_measured", "trace_not_pulled", "rails_buffer_full", "charts_failed", "statistics_differ",
})
TIER_ATTR = "cryptobench_tier"


def tier_of(code: str) -> str:
    """A code codes.yaml lacks is a bug, as for its level."""
    kind = codes()[code]["kind"]
    return VERY_IMPORTANT if code in VERY_IMPORTANT_CODES else KIND_TIERS[kind]


def of_line(code: str | None, level: int) -> str:
    """A logged line: the failure line very_important, a known code's tier, else important (an uncoded line is kept)."""
    if level >= CRYPTO_ERROR:
        return VERY_IMPORTANT
    return tier_of(code) if code in codes() else IMPORTANT


def progress(level: int) -> str:
    """A terminal-only progress line, the one opt-in form that is never stored."""
    return SLIGHTLY_DECORATIVE if level >= CRYPTO_INFO else DECORATIVE
