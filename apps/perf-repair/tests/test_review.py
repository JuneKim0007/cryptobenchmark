"""The accuracy sheet and its score over a small device folder written the way the engine writes it."""
import csv
import json

import yaml

import pytest

from cryptobench.shared.paths import AppTree, GroupingTree, RunTree
from perfrepair.dto.change import PairDiff
from perfrepair.dto.decision import OutboxRecord
from cryptobench.shared.catalogue.grouping import Item, Profile, items_document, profiles_document
from cryptobench.shared.catalogue.signature import Component, Signature
from perfrepair.dto.site import DOSSIERS_SCHEMA_VERSION, Scope, scope_id
from perfrepair.dto.dossier import Dossier, Option
from cryptobench.shared.errors.input_error import InputError
from perfrepair.review.__main__ import main
from perfrepair.review.score import score
from perfrepair.review.sheet import COLUMNS, read_sheet, write_sheet

FP = "aaaaaaaaaaaa"
AGENT = {"gateway": "g", "model": "m", "effort": "low", "webSearch": False}
ITEM = Item(1, "TypeA", "ALG", "P1", "fam")
SCOPE = Scope(scope_id("app", "A.java", "f", 2, "c"), "app", "A.java", 2, "c", "f", 1, 3, "TypeA", "ALG", "P1", "explicit", None, None, ("local",))
OPTION = "TypeA|ALG-B|P1"


def _outbox(root, *records):
    folder = root / "outbox" / FP
    folder.mkdir(parents=True)
    (root / "outbox" / "active").write_text(FP)
    for r in records:
        (folder / f"{r.seq:06d}.json").write_text(json.dumps(r.to_json()))


def _turn(status="accepted"):
    return {"session": 1, "turn": 1, "status": status, "problems": [], "text": "{}"}


def _log(device, job, *attempts):
    path = RunTree(device).log.ai(job)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"schemaVersion": 1, "job": job,
                                    "attempts": [{"n": n, "item": item, "turns": turns} for n, (item, turns) in enumerate(attempts, 1)]}))


@pytest.fixture
def device(tmp_path):
    grouping = GroupingTree(tmp_path)
    grouping.root.mkdir()
    grouping.items.write_text(json.dumps(items_document([ITEM])))
    grouping.profiles.write_text(json.dumps(profiles_document(
        {1: Profile("none", "x", True, True, signature=Signature((Component("function", "ALG"),)))})))
    _outbox(grouping.root, OutboxRecord(1, ITEM.key, "decided", 1, 1, {"group": "g1", "newGroup": {"id": "", "description": ""}, "reason": "same"}, (), AGENT),
            OutboxRecord(2, "other", "dropped", 1, 3, None, ("no json",), AGENT))
    _log(tmp_path, "grouping", (ITEM.key, [_turn(), _turn()]), ("x", [_turn(), _turn(), _turn("rejected")]))
    paths = AppTree(tmp_path, "app")
    paths.replace.mkdir(parents=True)
    paths.root.joinpath("app.json").write_text("{}")
    d = Dossier(SCOPE, "src", "TypeA|ALG|P1", (Option("R1", OPTION, {}, "not_planned", change="local-edit", diff=PairDiff("same", "same", "bytes", "local")),))
    paths.dossiers.write_text(json.dumps({"schemaVersion": DOSSIERS_SCHEMA_VERSION, "dossiers": [d.to_json()]}))
    row = {"scope": SCOPE.id, "decision": "replace", "option": OPTION, "edits": [], "risks": [], "reason": "faster"}
    _outbox(paths.replace, OutboxRecord(1, "unit", "decided", 1, 1, {"replacements": [row]}, (), AGENT))
    _log(tmp_path, "replace", ("unit", [_turn(), _turn("refused")]))
    return tmp_path


def test_a_row_per_decision_with_code_facts_pick_reason_and_empty_verdict(device):
    rows = {(r["kind"], r["item"]): r for r in write_sheet(device)}
    assert RunTree(device).review.decisions.read_text().splitlines()[0].split("\t") == list(COLUMNS) and "concerns" not in COLUMNS
    # riskiest first: a replace before any other kind
    assert list(rows) == [("replace", SCOPE.id), ("grouping", ITEM.key), ("grouping", "other")]
    group = rows[("grouping", ITEM.key)]
    assert (group["pick"], group["reason"], group["verdict"], group["note"]) == ("g1", "same", "", "")
    assert json.loads(group["facts"]) == {"family": "fam", "signature": {"function": "ALG"}}
    swap = rows[("replace", SCOPE.id)]
    assert swap["app"] == "app" and swap["pick"] == f"replace {OPTION}"
    assert (swap["pattern"], swap["patternReason"], group["pattern"]) == ("notFixed", "unknown_default", "")
    assert json.loads(swap["facts"])["change"] == "local-edit" and json.loads(swap["facts"])["sinks"] == ["local"]
    assert rows[("grouping", "other")]["pick"] == "(dropped)" and rows[("grouping", "other")]["reason"] == "no json"


def _fill(device, verdicts):
    path = RunTree(device).review.decisions
    rows = read_sheet(path)
    for r in rows:
        r["verdict"], r["note"] = verdicts.get(r["kind"], ("", ""))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def test_a_rebuild_keeps_what_a_person_filled_and_clears_a_changed_pick(device):
    write_sheet(device)
    _fill(device, {"grouping": ("ok", "looks right")})
    kept = {r["item"]: r for r in write_sheet(device)}
    assert (kept[ITEM.key]["verdict"], kept[ITEM.key]["note"]) == ("ok", "looks right")
    outbox = GroupingTree(device).root / "outbox" / FP / "000001.json"
    raw = json.loads(outbox.read_text())
    raw["decision"]["group"] = "g9"
    outbox.write_text(json.dumps(raw))
    assert {r["item"]: r["verdict"] for r in write_sheet(device)}[ITEM.key] == ""


def scored(device, fill):
    """The score's decisions, precision, accuracy and gate rejections after a person filled verdicts; or the refusal."""
    write_sheet(device)
    _fill(device, fill)
    try:
        doc = score(device)
    except InputError as e:
        return str(e)
    assert json.loads(RunTree(device).review.score.read_text()) == doc
    gate = doc["gateRejections"]
    return (doc["decisions"], doc["groupingPrecision"], doc["pickAccuracy"],
            (gate["calls"], gate["rejected"], gate["per100"], gate["byKind"]["replace"]["per100"]))


GATE = (7, 2, pytest.approx(200 / 7), 50)


# id, the verdicts a person filled per kind -> the score, or the refusal
@pytest.mark.parametrize("fill, outcome", [
    pytest.param({}, (3, {"value": None, "right": 0, "judged": 0}, {"value": None, "right": 0, "judged": 0}, GATE), id="nothing-judged"),
    pytest.param({"grouping": ("ok", ""), "replace": ("wrong", "")},
                 (3, {"value": 1.0, "right": 2, "judged": 2}, {"value": 0.0, "right": 0, "judged": 1}, GATE), id="only-judged-rows-count"),
    pytest.param({"grouping": ("maybe", "")}, "review_verdict: ['maybe'] in the sheet; a verdict is ok, wrong or empty",
                 id="a-verdict-outside-the-vocabulary"),
])
def test_score(device, fill, outcome):
    assert scored(device, fill) == outcome


def test_the_command_writes_the_sheet_and_prints_the_score(device, capsys):
    assert main(["score", str(device)]) == 0
    assert json.loads(capsys.readouterr().out)["decisions"] == 3 and RunTree(device).review.decisions.is_file()


def test_the_sheet_puts_the_riskiest_decisions_first():
    from perfrepair.review.sheet import risk
    rows = [{"kind": "grouping", "pick": "g"}, {"kind": "replace", "pick": "keep", "facts": "{}"},
            {"kind": "replace", "pick": "replace X", "facts": "{}"}, {"kind": "replace", "pick": "recommend Y", "facts": "{}"},
            {"kind": "replace", "pick": "replace Z", "facts": '{"label": "trade_off"}'}]
    assert [r["pick"] for r in sorted(rows, key=risk)] == ["recommend Y", "replace Z", "replace X", "keep", "g"]
