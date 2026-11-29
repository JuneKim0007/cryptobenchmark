"""The global.yaml a run reads: --config, CRYPTOBENCH_CONFIG, the user's, then the repository's."""
import os

from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared import paths


def global_config(argument):
    try:
        found = paths.settings_file(((argument, "--config"), (os.environ.get("CRYPTOBENCH_CONFIG"), "CRYPTOBENCH_CONFIG")),
                                    (paths.user_global(), paths.repo().default_global))
    except InputError as error:
        raise CommandError(str(error)) from None
    if found:
        return found
    repository = paths.repo()
    raise CommandError(f"no_global_config: no global.yaml; pass --config, set CRYPTOBENCH_CONFIG, or keep {repository.default_global.relative_to(repository.root)}")
