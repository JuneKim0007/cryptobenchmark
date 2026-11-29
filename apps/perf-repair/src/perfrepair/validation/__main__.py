"""python3 -m perfrepair.validation --device-results <dir> — validate every artifact; exit 1 on any problem."""
from __future__ import annotations

import argparse
import sys

from ..check.run import validate_run
from ..config.args import add_config_arg, load_settings
from ..config.device_results import add_device_results_arg, fill_device_results
from ..config.load import Loaded
from ..failure import reported
from ..log import attach
from ..screen.catalog import Catalog, screening_catalog
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.tty import answer


def main(argv: list[str] | None = None) -> int:
    attach()
    parser = LogParser(prog="python3 -m perfrepair.validation", description=__doc__.strip())
    add_device_results_arg(parser)
    add_config_arg(parser)
    args = parser.parse_args(argv)
    settings = load_settings(parser, args)
    try:
        catalog = screening_catalog(settings)
    except ValueError as e:
        parser.error(str(e))
    return reported(lambda: _validate(parser, args, settings, catalog))


def _validate(parser: argparse.ArgumentParser, args: argparse.Namespace, settings: Loaded, catalog: Catalog) -> int:
    fill_device_results(parser, args, settings)
    attach(args.device_results)
    if not args.device_results.is_dir():
        parser.error(f"not a directory: {args.device_results}")
    return _print(validate_run(args.device_results, catalog))


def _print(report: dict[str, list[str]]) -> int:
    for artifact, problems in report.items():
        answer(f"{artifact}: {'ok' if not problems else f'{len(problems)} problem(s)'}")
        for p in problems:
            answer(f"  - {p}")
    return 1 if any(report.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
