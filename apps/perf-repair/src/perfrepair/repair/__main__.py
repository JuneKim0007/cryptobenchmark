"""python3 -m perfrepair.repair — scopes → dossiers; replacements → edits → harness."""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from cryptobench.shared.paths import AppTree, RunTree
from ..app.facts.path_id import absolute, app_id
from ..dto.replacement import Replacement, read_replacements
from ..dto.site import Scope
from ..dto.unit import read_units
from ..dto.upgrade import UPGRADED
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.document.write import write_text
from .. import run_dir as rd
from ..config.args import add_config_arg, load_settings, perf_mode
from ..config.device_results import add_device_results_arg, fill_device_results
from ..log import attach
from cryptobench.shared.log.emit import step
from ..failure import reported
from ..dto.change import CHANGES, DROP_IN
from ..dto.perf_mode import GENERIC, PerfMode
from ..screen.catalog import screening_catalog
from ..validation.repair import validate_edits, validate_harness
from .dossier import dossier
from .edit import edit_app, load_specs
from .harness import harness as build_harness
from .inputs import read_effective
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.tty import answer
from cryptobench.shared.stop.terminate import terminate


def parse(argv: list[str] | None, refuses: bool = False) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    """refuses: a bad argument is a UsageError, for a caller that runs a step in-process."""
    ap = LogParser(prog="perfrepair.repair", refuses=refuses)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("dossier", "edit", "harness"):
        p = sub.add_parser(name)
        add_device_results_arg(p)
        add_config_arg(p)
        p.add_argument("--app", type=Path, required=True,
                       help="the app's source root, only read; its path gives the app's id, scope files are relative to it")
    sub.choices["dossier"].add_argument("--perf-mode", type=perf_mode, default=GENERIC, metavar="KEYS")
    sub.choices["dossier"].add_argument("--max-change", choices=CHANGES, default=DROP_IN)
    return ap, ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    attach()
    ap, a = parse(argv)
    return reported(lambda: _run(ap, a))


def body(argv: list[str]) -> None:
    """The command as a library call, for the guide: its failures, a bad argument and an invalid file among them, raise."""
    _run(*parse(argv, refuses=True))


def _run(ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    STEPS[a.command](ap, _located(ap, a))


def _located(ap: argparse.ArgumentParser, a: argparse.Namespace) -> argparse.Namespace:
    fill_device_results(ap, a)
    attach(a.device_results)
    a.source, a.app = absolute(a.app), app_id(a.device_results, a.app)
    return a


def _dossier(ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    dossier(a.device_results, a.app, a.source, screening_catalog(load_settings(ap, a)), PerfMode.parse(a.perf_mode),
            max_change=a.max_change)


def _load(paths: AppTree) -> tuple[dict[str, Scope], dict[str, Replacement]]:
    scopes = {s["id"]: Scope.from_json(s) for s in rd.read_scopes(paths.scopes)["scopes"]}
    replacements = read_replacements(read_json(paths.replacements))
    # an upgraded broken use is applied like a replace; replacements.json holds its static keep
    return scopes, replacements | {u.scope: u.replacement() for u in rd.load_upgrades(paths.upgrades) if u.status == UPGRADED}


def _report(problems: list[str]) -> None:
    for problem in problems:
        process_log.crypto_log(None, "artifact_invalid", problem)


def _refused(code: str, step_name: str, app: str, path: Path, problems: list[str]) -> None:
    """After the step's END: the file is not written, said once as the step's stop."""
    terminate(code, f"{path}: not written, {len(problems)} problem(s)", stage="repair", step=step_name, app=app)


def _edit(_ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    paths = AppTree(a.device_results, a.app)
    scopes, replacements = _load(paths)
    with step("repair", "edit", app=a.app) as s:
        doc = edit_app(scopes, list(replacements.values()), a.source, paths, load_specs(), read_units(read_json(paths.units)))
        problems = validate_edits(doc, a.app, set(scopes))
        if problems:
            s.outcome = "invalid"
            _report(problems)
        else:
            write_json(paths.edits, doc)
            applied = sum(e["status"] == "applied" for e in doc["edits"])
            s.count(replacements=len(doc["edits"]), applied=applied,
                    rejected=dict(Counter(e["reason"] for e in doc["edits"] if e["status"] != "applied")))
            s.wrote(paths.edits)
    if problems:
        _refused("edit_invalid", "edit", a.app, paths.edits, problems)
        return
    answer(f"{paths.edits}: {applied} of {len(doc['edits'])} replacements applied")


def _harness(_ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    paths = AppTree(a.device_results, a.app)
    scopes, replacements = _load(paths)
    edits = rd.read_edits(paths.edits)
    doc = rd.read_dossiers(paths.dossiers)
    dossiers = {d["scope"]["id"]: d for d in doc["dossiers"] + doc["upgrades"]}
    with step("repair", "harness", app=a.app) as s:
        doc = build_harness(paths, scopes, replacements, edits, dossiers, read_effective(RunTree(a.device_results).manifest),
                            read_units(read_json(paths.units)), frozenset(r["scope"]["id"] for r in doc["upgrades"]))
        problems = validate_harness(doc, a.app, paths.root, edits)
        if problems:
            s.outcome = "invalid"
            _report(problems)
        else:
            write_text(paths.harness, dump_yaml(doc))
            s.count(scopes=len(doc["scopes"]))
            s.wrote(paths.harness)
    if problems:
        _refused("harness_invalid", "harness", a.app, paths.harness, problems)
        return
    answer(f"{paths.harness}: {len(doc['scopes'])} scopes")


STEPS = {"dossier": _dossier, "edit": _edit, "harness": _harness}


if __name__ == "__main__":
    sys.exit(main())
