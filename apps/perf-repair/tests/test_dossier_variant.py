"""A scope's MEASURED lines and its evidence digest come from its pattern's benchmark variant only (its estimates: test_dossier.py)."""
from dataclasses import replace

from helpers import summary
from testkit.flows.perf_repair.names import TIMING
from dossier_data import GROUPS, M, ROWS, build, scope

from perfrepair.ai.select.units import evidence
from perfrepair.ai.select.render import pattern_line
from perfrepair.ai.select.rows import lines_of
from perfrepair.dto.lifecycle import Lifecycle, Step
from perfrepair.dto.dossier import Dossier
from perfrepair.dto.unit import Unit, UnitDossiers, unit_id
from perfrepair.result.primitives import build_table

# the fixed variant: the option halves the time, where notFixed shows 0.8
FIXED = [replace(r, rowId=f"{r.rowId}_fixed", variant="fixed", perCall="operation") for r in ROWS]
NOT_FIXED = [replace(r, rowId=f"{r.rowId}_notFixed", perCall="getInstanceInitAndOperation") for r in ROWS]
BOTH = FIXED + NOT_FIXED
MB = {**{f"{k}_notFixed": v for k, v in M.items()}, **{f"{k}_fixed": v for k, v in M.items()},
      "o64_fixed": {"timeNs": summary(50), "allocationCount": summary(12)}}
HELD = Lifecycle("partially_bounded", ("field", "depth1"), "field", (Step("use", "f", 3, "depth1"),))


def fixed_scope():
    return replace(scope(), lifecycle=HELD, pattern="fixed", patternReason="held_in_field", patternLines=(2, 3))


def test_the_render_names_the_category_and_the_measured_lines_are_its_variant(tmp_path):
    d = Dossier.from_json(build([fixed_scope()], tmp_path, rows=BOTH, measurements=MB)["dossiers"][0])
    assert pattern_line(d) == ("  pattern: fixed (held_in_field: a field holds the object, created outside the methods that "
                               "use it one method away); the estimates and measured lines are the fixed variant's, its "
                               "timed call redoing operation")
    status = {q["qualified"]: "accepted" for q in GROUPS["items"].values()}
    table = build_table(BOTH, {k: {m: v for m, v in by.items() if v is not None} for k, by in MB.items()}, status)
    assert {line.variant for _, line in lines_of(d, table)} == {"fixed"}


def test_the_evidence_digest_changes_with_the_pattern(tmp_path):
    d = Dossier.from_json(build([scope()], tmp_path, rows=BOTH, measurements=MB, perf=TIMING)["dossiers"][0])
    flipped = replace(d, scope=replace(d.scope, pattern="fixed", patternReason="held_in_field"))
    unit = Unit(unit_id("app", [d.key]), (d.key,))
    assert evidence(UnitDossiers(unit, (d,)), TIMING) != evidence(UnitDossiers(unit, (flipped,)), TIMING)
