"""--log-level, -q and -v for every entry point (LogParser): the tty threshold, set for this process and, by LEVEL_ENV, for each child that shares
the terminal; a child whose output its parent captures logs every level, and the parent's own threshold filters what it relays."""
from __future__ import annotations

import argparse
import functools
import os

from cryptobench.shared.errors.failures import UsageError
from cryptobench.shared.errors.input_error import InputError
from .levels import BY_NAME, CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO, NAMES, named
from .tty import set_tty_level

LEVEL_ENV = "CRYPTOBENCH_LOG_LEVEL"


class _Level(argparse.Action):
    """--log-level, -q or -v, each clearing the others: across a parser and its subcommand the last one given wins."""

    def __call__(self, parser, namespace, value, option=None):
        namespace.log_level, namespace.quiet = (None, True) if self.dest == "quiet" else (self.const or value, False)


def add_log_flags(parser: argparse.ArgumentParser, unset=None) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--log-level", choices=tuple(BY_NAME), default=unset, action=_Level,
                       help=f"the lowest level the terminal shows (default: {LEVEL_ENV}, else info); no flag changes what the log files keep")
    group.add_argument("-q", "--quiet", nargs=0, default=False if unset is None else unset, action=_Level,
                       help="the terminal shows errors only: --log-level error")
    group.add_argument("-v", "--verbose", dest="log_level", nargs=0, const=NAMES[CRYPTO_DEBUG], default=unset, action=_Level,
                       help="the terminal shows every level: --log-level debug")


class _Refusing(argparse.ArgumentParser):
    """refuses: a bad argument is a UsageError, for a command another one calls in-process, which is no process to exit."""

    def __init__(self, *arguments, refuses: bool = False, **options):
        super().__init__(*arguments, **options)
        self.refuses = refuses

    def error(self, message):
        if self.refuses:
            raise UsageError(f"usage: {message}")
        super().error(message)


class _Subcommand(_Refusing):
    """A subcommand's parser: the flags again, unset unless given, so the ones before the subcommand stand."""

    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        add_log_flags(self, argparse.SUPPRESS)


def apply_log_flags(options: argparse.Namespace) -> int:
    """The flag, else the parent's LEVEL_ENV, else info; an invalid LEVEL_ENV is log_level_invalid."""
    if options.quiet:
        level = CRYPTO_ERROR
    elif options.log_level:
        level = named(options.log_level, "--log-level")
    elif os.environ.get(LEVEL_ENV):
        level = named(os.environ[LEVEL_ENV], LEVEL_ENV)
    else:
        level = CRYPTO_INFO
    set_tty_level(level)
    os.environ[LEVEL_ENV] = NAMES[level]
    return level


class LogParser(_Refusing):
    """An entry point's parser: the log flags registered, and applied once the arguments are parsed; a refusal is the parser's own error."""

    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        add_log_flags(self)

    def add_subparsers(self, **options):
        options.setdefault("parser_class", functools.partial(_Subcommand, refuses=self.refuses))
        return super().add_subparsers(**options)

    def parse_args(self, args=None, namespace=None):
        options = super().parse_args(args, namespace)
        try:
            apply_log_flags(options)
        except InputError as error:
            self.error(str(error))
        return options


def captured(env: dict[str, str]) -> dict[str, str]:
    """A child's environment when its parent captures its output (a file, a pipe): it logs every level."""
    return {**env, LEVEL_ENV: NAMES[CRYPTO_DEBUG]}
