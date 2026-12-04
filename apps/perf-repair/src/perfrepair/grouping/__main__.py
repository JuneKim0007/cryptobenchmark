"""python3 -m perfrepair.grouping {build,assign,report} — the grouping stage, one step per command.
  build   --device-results <dir>                           items.json, profiles.json, screen.json;
          with device.screening.aiReview [--agent ...] [--prompts DIR] the classify model reviews the unknown items first
  assign  --device-results <dir> [--agent ...] [--prompts DIR] [--turns 3] [--sessions 2] [--limit N]
  report  --device-results <dir>                            checks.json, groups.json
  interop-plan --device-results <dir>                         interop_plan.yaml from groups.json
  interop-read --device-results <dir> --results <interop.yaml>  interop.yaml imported; report rerun with its findings
Every step fills unset values from perfrepair.yaml (--perfrepair-config FILE), the folder from --results-root and device.id; see docs/settings.md."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cryptobench.shared.paths import GroupingTree, RunTree
from ..ai.runtime.engine.ask import Limits
from ..ai.runtime.gateway.args import add_agent_args
from ..ai.runtime.gateway.spawn import spawn
from ..ai.runtime.prompt.args import add_prompt_args, load_prompts
from ..config.args import add_config_arg, fill, positive_int
from ..config.device_results import add_device_results_arg, bind_device
from ..inputs.table import (GROUPING_ASSIGN, GROUPING_LIMIT, GROUPING_SESSIONS, GROUPING_TURNS,
                            SCREENING_CLASSIFY)
from ..failure import reported
from ..log import attach
from ..screen.catalog import ai_review, screening_catalog
from .build.stage import build_stage
from .interop_plan import write_plan
from .interop_read import import_results
from ..ai.parse.algorithm_classify import command as classify_cmd
from ..ai.parse.algorithm_classify.command import Reviewer
from ..ai.parse.grouping_assign import command as assign_cmd
from .report.checks import report
from cryptobench.shared.stop.interrupt import stop_like_ctrl_c
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.tty import answer


BUILD_MODEL_FLAGS = ("agent", "auth", "model", "effort", "prompts")


def parse(argv: list[str] | None, refuses: bool = False) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    """refuses: a bad argument is a UsageError, for a caller that runs a step in-process."""
    ap = LogParser(prog="perfrepair.grouping", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, refuses=refuses)
    sub = ap.add_subparsers(dest="step", required=True)
    b = sub.add_parser("build")
    add_device_results_arg(b)
    add_agent_args(b, role=SCREENING_CLASSIFY)
    add_prompt_args(b)
    a = sub.add_parser("assign")
    add_device_results_arg(a)
    add_agent_args(a, role=GROUPING_ASSIGN)
    add_prompt_args(a)
    a.add_argument("--turns", type=positive_int, help=f"default: device.grouping.turns, else {Limits.turns}")
    a.add_argument("--sessions", type=positive_int, help=f"default: device.grouping.sessions, else {Limits.sessions}")
    a.add_argument("--limit", type=positive_int, help="decide at most this many items in this call; the next call resumes; "
                                             "default: device.grouping.limit, else all")
    r = sub.add_parser("report")
    add_device_results_arg(r)
    add_config_arg(r)
    ip = sub.add_parser("interop-plan")
    add_device_results_arg(ip)
    add_config_arg(ip)
    ir = sub.add_parser("interop-read")
    add_device_results_arg(ir)
    add_config_arg(ir)
    ir.add_argument("--results", type=Path, required=True, help="cryptobenchmark's <device>/interop/interop.yaml")
    for parser in sub.choices.values():
        parser.set_defaults(parser=parser)
    return ap, ap.parse_args(argv)


def _assign(ap: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    settings = bind_device(ap, args)
    library = load_prompts(ap, args, settings)
    fill(settings, args, {"turns": GROUPING_TURNS, "sessions": GROUPING_SESSIONS, "limit": GROUPING_LIMIT})
    assign_cmd.assign(GroupingTree(args.device_results), spawn(args, settings, assign_cmd.dry_run()), library,
                      Limits(args.turns, args.sessions), args.limit)


def main(argv: list[str] | None = None) -> int:
    stop_like_ctrl_c()
    attach()
    ap, args = parse(argv)
    return reported(lambda: _run(ap, args))


def body(argv: list[str]) -> None:
    """The command as a library call, for the guide: its failures, a bad argument among them, raise."""
    _run(*parse(argv, refuses=True))


def _run(ap: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    {"build": _build, "assign": _assign}.get(args.step, _file_step)(ap, args)


def _build(ap: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    settings = bind_device(ap, args)
    reviewer = None
    if ai_review(settings):
        reviewer = Reviewer(spawn(args, settings, classify_cmd.dry_run()), load_prompts(ap, args, settings))
    elif given := [f"--{name}" for name in BUILD_MODEL_FLAGS if getattr(args, name) is not None]:
        args.parser.error(f"{', '.join(given)} only apply with device.screening.aiReview; build alone calls no model")
    paths = build_stage(RunTree(args.device_results).manifest, args.device_results, screening_catalog(settings), reviewer)
    answer(f"wrote {paths.items}, {paths.profiles} and {paths.screen}")


def _file_step(ap: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    bind_device(ap, args)
    paths = GroupingTree(args.device_results)
    if args.step == "report":
        document = report(paths)
        answer(f"{len(document['groups'])} contract rows, {len(document['dropped'])} dropped -> {paths.groups}")
    elif args.step == "interop-plan":
        answer(f"{len(write_plan(paths))} pairs -> {paths.interop_plan}")
    else:
        results = import_results(paths, args.results)
        counts = {r: sum(1 for p in results if p.result == r) for r in sorted({p.result for p in results})}
        document = report(paths)
        answer(f"{len(results)} pairs {counts} -> {paths.interop}; {len(document['groups'])} groups -> {paths.groups}")


if __name__ == "__main__":
    sys.exit(main())
