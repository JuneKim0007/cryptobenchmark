#!/usr/bin/env python3
"""One command for benchmark then guided repair, from one settings index: apps/cli/facade.py --settings <settings.yaml> [--check]"""
import sys

import facade  # noqa: F401  first: it names a missing library and puts the benchmark runner on the path

# isort: split
import dependencies  # noqa: F401  next: it reports a missing PyYAML, which everything below needs
from cryptobench.shared import paths
from facade import tree
from facade.check import check
from facade.phases import run_phases, said
from facade.tree import CATALOG
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.crypto_log import coded_parts, process_log
from cryptobench.shared.log.attach import LIBRARY_ROOT, attach, command_run
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.levels import CRYPTO_ERROR, known_level
from cryptobench.shared.log.tty import answer
from cryptobench.shared.stop.interrupt import stop_like_ctrl_c
from cryptobench.shared.stop.exit_line import exit_line


def problem_parts(problem):
    """A check problem as (code, detail): its own code when codes.yaml knows it, else check_problem with the whole line."""
    code, detail = coded_parts(one_line(problem))
    return (code, detail) if known_level(code) is not None else ("check_problem", one_line(problem))


def _report(checked):
    """One coded line for the check; the problems past the first come before it, so the last line is the outcome."""
    if not checked.problems:
        files = sum(n.kind != CATALOG for n in checked.nodes)
        catalogs = len(checked.nodes) - files
        answer("\n".join(tree.lines(checked.nodes)))
        said("check", "check_ok", f"{files} nodes, {catalogs} catalogs")
        return 0
    for problem in checked.problems[1:]:
        process_log.derive(process="check").crypto_log(CRYPTO_ERROR, *problem_parts(problem))
    more = f" (and {len(checked.problems) - 1} more above)" if len(checked.problems) > 1 else ""
    code, detail = problem_parts(checked.problems[0])
    # a failed check is a failure line whatever its code
    said("check", code, f"{detail}{more}", CRYPTO_ERROR)
    return 1


def main():
    stop_like_ctrl_c()
    parser = LogParser(description=__doc__)
    parser.add_argument("--settings", required=True, metavar="FILE", help=f"the root settings index ({paths.repo().facade_example.relative_to(paths.repo().root)})")
    parser.add_argument("--check", action="store_true",
                        help="resolve and verify the tree, then stop: no app build, no device, no model; the parsers of "
                             "global.yaml run on the JVM through the host tool, which Gradle compiles on first use")
    options = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    checked = check(options.settings)
    code = _report(checked)
    if options.check:
        return code
    if code != 0:
        said("crypto", "crypto_not_run", "the check failed")
        said("guided", "guided_not_run", "the check failed")
        return code
    return run_phases(checked.index, tree.document(checked.nodes))


if __name__ == "__main__":
    # the facade's own run: its lines join the device folder's log/crypto.log once the crypto phase names that folder
    attach(LIBRARY_ROOT, (), kept=True)
    with command_run() as run:
        try:
            code = main()
        except (Exception, KeyboardInterrupt) as error:
            code = exit_line(error, trace=None)
        run.outcome = "ok" if code == 0 else f"exit {code}"
    sys.exit(code)
