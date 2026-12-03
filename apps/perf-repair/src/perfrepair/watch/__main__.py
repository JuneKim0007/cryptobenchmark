"""python3 -m perfrepair.watch <device-results> [--from-start] — follows <device>/log/events.jsonl: one line per
finished step, a running counter per model step; exits when a run ends, or on Ctrl-C."""
from __future__ import annotations

import sys
from pathlib import Path

from cryptobench.shared.errors.glossary import INTERRUPTED, exit_of
from cryptobench.shared.paths import RunTree
from ..log.watch import watch
from cryptobench.shared.stop.exit_line import exit_line
from cryptobench.shared.log.flags import LogParser


def main(argv: list[str] | None = None) -> int:
    ap = LogParser(prog="perfrepair.watch", description=__doc__)
    ap.add_argument("device_results", type=Path, help="the device's results folder, <results root>/<device id>")
    ap.add_argument("--from-start", action="store_true", help="print the events already written first")
    ap.add_argument("--interval", type=float, default=0.5, help="seconds between polls; default 0.5")
    a = ap.parse_args(argv)
    try:
        return watch(RunTree(a.device_results.expanduser()).log.events, a.from_start, sys.stdout, sys.stdout.isatty(), a.interval)
    except KeyboardInterrupt:
        print(file=sys.stdout)
        return exit_of(INTERRUPTED)
    except ValueError as e:
        return exit_line(e)


if __name__ == "__main__":
    sys.exit(main())
