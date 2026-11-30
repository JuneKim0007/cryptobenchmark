"""The took: line of a timed step."""
import time

from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.stdout import TOOK, seconds


def elapsed(label, started):
    process_log.data(TOOK, f"{label} in {seconds((time.monotonic() - started) * 1000)}")
