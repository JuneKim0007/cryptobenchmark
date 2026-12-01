"""python3 -m perfrepair.log summary <device-results> [--run ID | --last] [--json] — <device>/log/events.jsonl, every run
by default, per stage and per app folder: time, items, model calls, rejections and their top problems, the slowest
items, tokens and cost; last the status lines of the runs shown, as log/status.log holds them."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cryptobench.shared.paths import RunTree
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.events_read import read_events
from .summary import summarize
from .summary_text import summary_lines
from cryptobench.shared.stop.exit_line import exit_line
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.tty import answer


def main(argv: list[str] | None = None) -> int:
    ap = LogParser(prog="perfrepair.log", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("summary")
    s.add_argument("device_results", type=Path, help="the device's results folder, <results root>/<device id>")
    narrow = s.add_mutually_exclusive_group()
    narrow.add_argument("--run", help="only this run id from events.jsonl; default: every run")
    narrow.add_argument("--last", action="store_true", help="only the newest run")
    s.add_argument("--json", action="store_true", help="the summary as JSON")
    a = ap.parse_args(argv)
    path = RunTree(a.device_results.expanduser()).log.events
    try:
        if not path.is_file():
            raise InputError(f"missing_file: {path}; no command has run on this device folder")
        doc = summarize(read_events(path), a.run, a.last)
    except ValueError as e:
        return exit_line(e)
    answer(json.dumps(doc, indent=1) if a.json else "\n".join(summary_lines(doc)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
