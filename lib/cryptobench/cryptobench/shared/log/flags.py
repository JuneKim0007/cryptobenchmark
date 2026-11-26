"""--log-level and -q, parsed here for every entry point: the tty threshold, set for this process and, by LEVEL_ENV, for each child it starts."""
from __future__ import annotations

import argparse
import os

from .levels import BY_NAME, CRYPTO_ERROR, CRYPTO_INFO, NAMES, named
from .tty import set_tty_level

LEVEL_ENV = "CRYPTOBENCH_LOG_LEVEL"


def add_log_flags(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--log-level", choices=tuple(BY_NAME), help=f"the lowest level the terminal shows (default: {LEVEL_ENV}, else info); "
                                                                   "crypto.log keeps every level")
    group.add_argument("-q", "--quiet", action="store_true", help="the terminal shows errors only: --log-level error")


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
