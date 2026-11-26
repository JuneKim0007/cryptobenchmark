"""One way to stop with a readable message: one coded error line, exit 1."""
import contextlib
import sys


def fail(message):
    """crypto_log at ERROR; dependencies.py reports a missing cryptobench or PyYAML through here, before either imports."""
    try:
        from cryptobench.shared.log.crypto_log import coded_parts, process_log
        from cryptobench.shared.log.levels import CRYPTO_ERROR
    except ImportError:
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(1)
    process_log.crypto_log(CRYPTO_ERROR, *coded_parts(message))
    raise SystemExit(1)


@contextlib.contextmanager
def reported():
    """A CommandError as fail() prints it; CommandError is imported here because dependencies.py imports this file before it checks for cryptobench."""
    from cryptobench.shared.errors.failures import CommandError
    try:
        yield
    except CommandError as error:
        fail(str(error))

