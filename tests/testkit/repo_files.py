"""The checkout's files that tests read and production never does, Python's twin of RepositoryFiles.kt: tests/contracts/, the module
examples, perf-repair's example files, and a run folder's bug log."""
from pathlib import Path

from cryptobench.shared import paths

ROOT = paths.repo().root
CONTRACTS = ROOT / paths.TESTS / paths.CONTRACTS
DOCUMENTS = CONTRACTS / paths.CONTRACT_DOCUMENTS
YAML_CODEC = CONTRACTS / paths.CONTRACT_YAML_CODEC
RUNNER = CONTRACTS / paths.CONTRACT_RUNNER
CATALOGUE = CONTRACTS / paths.CONTRACT_CATALOGUE
PERFREPAIR_EXAMPLE = paths.repo().perf_repair_config / "perfrepair.example.yaml"
TARGETS_EXAMPLE = paths.repo().perf_repair_config / "targets.example.yaml"
DOTENV_EXAMPLE = paths.repo().perf_repair_config / ".env.example"


def example(module: str, name: str) -> Path:
    return paths.repo().gradle_root / "modules" / module / paths.EXAMPLE / name


def bug_log(run_dir) -> Path:
    return Path(run_dir) / paths.BUG_LOG
