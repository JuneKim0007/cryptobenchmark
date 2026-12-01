"""Add-only merge of a delta's cases into the stored benchmark: every changed file is written new beside the old one, and
manifest.yaml, renamed in last, is the one switch, so an interrupted merge leaves the stored benchmark whole."""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from cryptobench.shared.paths import BENCHMARK, BENCHMARK_JSON, PROCESS_FORM, RunTree
from cryptobench.shared.results.manifest import read_manifest
from ..dto.dossier import SETUP_DRIFT
from ..files import write_text_making_parents
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.document.document import parse_yaml, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.results.manifest import write as write_manifest

PLANNED = ("prepared", "skipped")
NO_PLAN = "null"


@dataclass(frozen=True)
class Merged:
    added: tuple[str, ...]
    folder: str


def _tag(case: dict, session: str, comparison: str) -> dict:
    return {**case, "session": session, **({"sessionDrift": True} if comparison == SETUP_DRIFT else {})}


def _filled(case: dict, theirs: dict | None, metrics, session: str, comparison: str) -> dict:
    """The delta's runs of the metrics the stored case lacks, beside its own untouched; the case reads as the delta's
    session, so a comparison through it says cross_session."""
    new = {m: theirs["metrics"][m] for m in metrics if theirs and m in theirs["metrics"] and m not in case["metrics"]}
    if not new:
        return case
    return _tag({**case, "metrics": {**case["metrics"], **new}, "filled": sorted(new)}, session, comparison)


def _added(stored: list[dict], delta: list[dict], ids: set[str], fill: dict, session: str, comparison: str) -> list[dict]:
    present = {c["id"] for c in stored}
    clash = sorted(ids & present)
    if clash:
        raise InputError(f"merge_refused: {', '.join(clash)} already in the stored benchmark; a merge only adds")
    theirs = {c["id"]: c for c in delta}
    kept = [_filled(c, theirs.get(c["id"]), fill.get(c["id"], ()), session, comparison) for c in stored]
    return kept + [_tag(c, session, comparison) for c in delta if c["id"] in ids]


def _benchmarks(stored: dict, delta: dict, ids: set[str], fill: dict, session: str, comparison: str) -> dict:
    return {**stored, "cases": _added(stored.get("cases") or [], delta.get("cases") or [], ids, fill, session, comparison)}


def _plan_file(key: str, stored: dict, delta: dict) -> dict:
    """prepared and skipped: the delta's entries the stored file lacks; a lost case is planned there already."""
    field = "cases" if key == "prepared" else "skipped"
    have = stored.get(field) or []
    known = {c.get("id") for c in have} if key == "prepared" else {repr(c) for c in have}
    new = [c for c in delta.get(field) or [] if (c.get("id") if key == "prepared" else repr(c)) not in known]
    return {**stored, field: have + new}


def _samples(docs: list[dict]) -> dict[tuple[str, str], tuple[int, ...]]:
    """Per (case, metric) its run count in each document: the merged benchmark first, then each process file."""
    out: dict[tuple[str, str], list[int]] = {}
    for n, doc in enumerate(docs):
        for c in doc.get("cases") or []:
            for m, v in (c.get("metrics") or {}).items():
                out.setdefault((c["id"], m), [0] * len(docs))[n] = len(v.get("runs") or ())
    return {k: tuple(v) for k, v in out.items()}


def _planned_alike(folder: Path, files: dict) -> dict[str, str]:
    """Per planned case its harness block: what sets its samples, an override included; a case no plan holds has none."""
    plan = read_yaml(folder / files["prepared"]) if files.get("prepared") else {}
    return {c["id"]: json.dumps(c.get("harness"), sort_keys=True) for c in plan.get("cases") or []}


def _same_samples(mine: dict, theirs: dict, merged: set[str], setup: dict, their_setup: dict) -> None:
    """A shared case is held to its own counts, an added or filled one to the stored cases' planned alike, whatever the item."""
    alike: dict[tuple[str | None, str], set] = {}
    for (cid, m), counts in mine.items():
        alike.setdefault((setup.get(cid, NO_PLAN), m), set()).add(counts)
    for (cid, m), counts in sorted(theirs.items()):
        added = alike.get((their_setup.get(cid, NO_PLAN), m)) if cid in merged else None
        expected = {mine[cid, m]} if (cid, m) in mine else added
        if expected and counts not in expected:
            what = "per process" if {c[0] for c in expected} == {counts[0]} else "runs"
            raise InputError(f"merge_refused: unequal_samples: {cid}.{m}: {what} {list(counts)} in the delta, "
                        f"{min(map(list, expected))} stored")


def merge_delta(folder: Path, staged: Path, ids: set[str], session: str, comparison: str, retried=(),
                fill: dict | None = None) -> Merged:
    """ids: the delta's cases to add; one already stored refuses the merge, never replaces a case; retried: the lost cases
    this delta measured again; fill: per stored case the metrics it lacks, taken from the delta's same case."""
    folder, staged, fill = Path(folder), Path(staged), fill or {}
    manifest, delta = read_manifest(RunTree(folder).manifest)[0], read_manifest(RunTree(staged).manifest)[0]
    files = dict(manifest.files)
    mine = [read_json(folder / p) for p in [files["benchmark"], *(files.get("processes") or ())]]
    theirs = [read_json(staged / p) for p in [delta.files["benchmark"], *(delta.files.get("processes") or ())]]
    _same_samples(_samples(mine), _samples(theirs), ids | set(fill), _planned_alike(folder, files),
                  _planned_alike(staged, delta.files))
    out = Path(BENCHMARK) / f"merged-{session}"
    merged = _benchmarks(mine[0], theirs[0], ids, fill, session, comparison)
    texts = {"benchmark": json_text(merged)}
    for n, (a, b) in enumerate(zip(mine[1:], theirs[1:]), 1):
        texts[PROCESS_FORM.format(n)] = json_text(_benchmarks(a, b, ids, fill, session, comparison))
    for key in PLANNED:
        if files.get(key) and delta.files.get(key):
            texts[key] = dump_yaml(_plan_file(key, read_yaml(folder / files[key]), read_yaml(staged / delta.files[key])))
    for key, text in texts.items():
        name = f"{key}/{BENCHMARK_JSON}" if key.startswith("process-") else f"{key}.yaml" if key in PLANNED else BENCHMARK_JSON
        write_text_making_parents(folder / out / name, text)
    files.update({k: str(out / (f"{k}.yaml" if k in PLANNED else BENCHMARK_JSON)) for k in texts if not k.startswith("process-")})
    if files.get("processes"):
        files["processes"] = [str(out / PROCESS_FORM.format(n) / BENCHMARK_JSON) for n in range(1, len(files["processes"]) + 1)]
    counts = dict(manifest.counts)
    counts["measured"] = counts.get("measured", 0) + len(ids)
    if "prepared" in texts:
        counts["prepared"] = len(parse_yaml(texts["prepared"], "prepared").get("cases") or [])
    filled = {c["id"]: c["filled"] for c in merged["cases"] if c["id"] in fill and c.get("session") == session and c.get("filled")}
    deltas = (*manifest.deltas, {"session": session, "cases": sorted(ids), "comparison": comparison,
                                                     "from": str(staged), **({"filled": filled} if filled else {})})
    tried = tuple(sorted(set(manifest.retried) | set(retried)))
    write_manifest(folder, replace(manifest, files=files, counts=counts, deltas=deltas, retried=tried).to_json())
    return Merged(tuple(sorted(ids)), str(out))
