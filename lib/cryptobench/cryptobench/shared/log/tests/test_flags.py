"""The tty level: the last of --log-level, -q and -v across a parser and its subcommand, else the parent's variable, else info; exported to
children, and a captured child logs every level for its parent to filter."""
import argparse
import os
import subprocess
import sys

import pytest

from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.flags import LEVEL_ENV, LogParser, add_log_flags, apply_log_flags, captured
from cryptobench.shared.log.levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO, CRYPTO_WARN, NAMES
from cryptobench.shared.log.tty import TTY, relay, set_tty_level

pytestmark = pytest.mark.isolated_logging()


def plain(argv):
    parser = argparse.ArgumentParser()
    add_log_flags(parser)
    return apply_log_flags(parser.parse_args(argv))


def with_subcommand(argv):
    parser = LogParser()
    parser.add_subparsers(dest="command").add_parser("summary")
    parser.parse_args(argv)


@pytest.mark.parametrize("env, parse, argv, level", [
    (None, plain, (), CRYPTO_INFO), (None, plain, ("--log-level", "debug"), CRYPTO_DEBUG),
    ("warn", plain, (), CRYPTO_WARN), (None, plain, ("--log-level", "warn"), CRYPTO_WARN),
    ("debug", plain, (), CRYPTO_DEBUG), (None, plain, ("--verbose",), CRYPTO_DEBUG), ("debug", plain, ("-q",), CRYPTO_ERROR),
    ("loud", plain, (), "log_level_invalid"), (None, plain, ("-q", "--log-level", "debug"), ("usage", "not allowed with")),
    ("loud", with_subcommand, ["summary"], ("usage", "log_level_invalid: ")),
    (None, with_subcommand, ["-q", "summary"], CRYPTO_ERROR), (None, with_subcommand, ["summary", "--log-level", "debug"], CRYPTO_DEBUG),
    (None, with_subcommand, ["summary"], CRYPTO_INFO), (None, with_subcommand, ["-q", "summary", "--log-level", "debug"], CRYPTO_DEBUG),
    (None, with_subcommand, ["--log-level", "debug", "summary", "-q"], CRYPTO_ERROR), (None, with_subcommand, ["-q", "summary", "-v"], CRYPTO_DEBUG),
    (None, with_subcommand, ["-v", "summary", "-q"], CRYPTO_ERROR),
], ids=["no-env-info", "flag-exports-env", "env-warn", "flag-warn", "env-debug", "flag-verbose", "flag-outranks-env", "env-loud-refused",
        "quiet-with-level-usage", "subcommand-env-loud-usage", "q-before", "level-after", "none", "q-then-level", "level-then-q", "q-then-v",
        "v-then-q"])
def test_level(env, parse, argv, level, monkeypatch, capsys):
    if env:
        monkeypatch.setenv(LEVEL_ENV, env)
    if isinstance(level, tuple):
        with pytest.raises(SystemExit) as stopped:
            parse(argv)
        assert stopped.value.code == 2 and level[1] in capsys.readouterr().err.splitlines()[-1]
    elif isinstance(level, str):
        with pytest.raises(InputError, match=f"^{level}: {LEVEL_ENV}: 'loud' is not one of debug, info, notice, warn, error$"):
            parse(argv)
    else:
        parse(argv)
        assert (TTY.level, os.environ[LEVEL_ENV]) == (level, NAMES[level])


INHERITS = ("import argparse; from cryptobench.shared.log.flags import add_log_flags, apply_log_flags; "
            "p = argparse.ArgumentParser(); add_log_flags(p); print(apply_log_flags(p.parse_args([])))")
EVERY_LEVEL = ("from cryptobench.shared.log.flags import LogParser; from cryptobench.shared.log.crypto_log import process_log; "
               "LogParser().parse_args([]); [process_log.crypto_log(l, None, f'at {l}') for l in (10, 20, 30)]")


@pytest.mark.process
@pytest.mark.parametrize("parent, env, code, printed, relayed", [
    (("--log-level", "warn"), lambda env: env, INHERITS, [str(CRYPTO_WARN)], None),
    ((), lambda env: captured({**env, LEVEL_ENV: "error"}), EVERY_LEVEL, ["debug: at 10", "at 20", "warning: at 30"],
     ("at 20\nwarning: at 30\n", "error: x: y\n")),
], ids=["inherits-the-parent-s", "captured-logs-every-level-parent-relays-at-its-own"])
def test_child_level(parent, env, code, printed, relayed, capsys):
    plain(parent)
    child = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env(dict(os.environ)), check=True)
    assert child.stdout.splitlines() == printed
    if relayed:
        set_tty_level(CRYPTO_INFO)
        capsys.readouterr()
        for line in child.stdout.splitlines() + ["error: x: y"]:
            relay(line)
        assert capsys.readouterr() == relayed
