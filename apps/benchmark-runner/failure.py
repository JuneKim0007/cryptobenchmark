"""The bootstrap failure line, before cryptobench may import: one coded error line and its code's exit (1 before the import); reported(), a CommandError as its failure line
and exit at once."""
import contextlib
import sys


def fail(message):
    """crypto_log at ERROR; dependencies.py reports a missing cryptobench or PyYAML through here, before either imports."""
    try:
        from cryptobench.shared.errors.glossary import exit_of
        from cryptobench.shared.log.crypto_log import coded_parts, process_log
        from cryptobench.shared.log.levels import CRYPTO_ERROR
    except ImportError:
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(1)
    code, detail = coded_parts(message)
    process_log.crypto_log(CRYPTO_ERROR, code, detail)
    raise SystemExit(exit_of(code))


@contextlib.contextmanager
def reported():
    """A CommandError's line now, through exit_line; imported here because dependencies.py imports this file before it checks for cryptobench."""
    from cryptobench.shared.errors.failures import CommandError
    from cryptobench.shared.stop.exit_line import exit_line
    try:
        yield
    except CommandError as error:
        raise SystemExit(exit_line(error))

