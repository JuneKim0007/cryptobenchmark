"""python3 -m perfrepair.validation.invariants <device folder> — every grouping and scoping invariant; exit 1 on a blocking one."""
from __future__ import annotations

import sys
from pathlib import Path

from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.document.write import write_text
from ..finding import BLOCKING, blocking, counts
from . import run_invariants
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.tty import answer


def main(argv: list[str] | None = None) -> int:
    parser = LogParser(prog="python3 -m perfrepair.validation.invariants", description=__doc__.strip())
    parser.add_argument("device", type=Path, help="a device folder: grouping/ and one folder per app")
    parser.add_argument("--apps", type=Path, help="the folder holding the app trees, when app.json's root moved")
    parser.add_argument("--against", type=Path, help="another device folder: grouping stability between the two")
    parser.add_argument("--json", type=Path, help="write the findings and counts here too")
    args = parser.parse_args(argv)
    if not args.device.is_dir():
        parser.error(f"not a directory: {args.device}")
    found = run_invariants(args.device, args.apps, args.against)
    for v in sorted(found, key=lambda v: (v.severity != BLOCKING, v.invariant, v.subject)):
        answer(v.line())
    table = counts(found)
    for name, by in table.items():
        answer(f"{name}: " + ", ".join(f"{n} {s}" for s, n in sorted(by.items())))
    answer(f"invariants: {len(blocking(found))} blocking, {len(found) - len(blocking(found))} other")
    if args.json:
        write_text(args.json, json_text({"counts": table, "findings": [v.to_json() for v in found]}) + "\n")
    return 1 if blocking(found) else 0


if __name__ == "__main__":
    sys.exit(main())
