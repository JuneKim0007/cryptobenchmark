"""algorithms/engine-operations.yaml: per engine type the operations the harness times."""
from cryptobench.shared import paths
from cryptobench.shared.document.document import read_yaml

ENGINE_OPERATIONS = paths.repo().engine_operations


def operations():
    """So a reader of the run needs no path into this repository."""
    return {t: list(ops) for t, ops in (read_yaml(ENGINE_OPERATIONS).get("types") or {}).items()}
