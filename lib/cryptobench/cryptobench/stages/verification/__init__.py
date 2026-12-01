"""The verification stage: a --check run over every planned case and its known answers, an --interop run over perf-repair's pairs, a --harness run over its scopes."""
from cryptobench.stages.verification.check import check_run, require_check_run
from cryptobench.stages.verification.harness import checked_folder, harness_run
from cryptobench.stages.verification.interop import interop_run
from cryptobench.stages.verification.scope.code_digest import digest as harness_digest

__all__ = ["check_run", "checked_folder", "harness_digest", "harness_run", "interop_run", "require_check_run"]
