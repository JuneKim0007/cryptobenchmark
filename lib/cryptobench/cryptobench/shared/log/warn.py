"""warn(): a `warning:` line through crypto_log at WARN, added to the run's problems when it keeps a list."""
from .crypto_log import coded_parts, process_log
from .levels import CRYPTO_WARN


def warn(line, problems=None):
    process_log.crypto_log(CRYPTO_WARN, *coded_parts(line), problems=problems)
