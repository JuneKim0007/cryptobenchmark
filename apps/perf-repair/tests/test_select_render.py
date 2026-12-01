"""Select's message and the evidence digest it is decided on: members that stay, links, shared source, measured lines,
run warnings, unknown input size."""
import dataclasses

import pytest

from select_data import dossier, item, linked

from perfrepair.ai.select.render import render
from perfrepair.ai.select.unit_candidates import unit_candidates
from perfrepair.ai.select.units import evidence
from perfrepair.dto.dossier import Estimate, Option
from perfrepair.dto.perf_mode import GENERIC_MODE, PerfMode
from perfrepair.dto.primitives import PrimitiveLine, PrimitivesTable
from perfrepair.dto.unit import PairInterop, Stay, UnitDossiers
from cryptobench.shared.stats.units import DisplayUnits

A = dossier()
C = dossier(file="src/Pair.kt", options=(Option("R1", "TypeA|ALG-A/MODE-X|P3", {}, "pass", (Estimate("timeNs", 0.8, 0.99, 40, "OP1 key 128 input 1024"),)),),
            sinks=("local",), key_source="derived")


def _table():
    def line(provider, ns, op="OP1", key=128):
        return PrimitiveLine("TypeA", "ALG-A/MODE-X", provider, op, key, "WARM", "notFixed", "accepted",
                             {"timeNs@64": ns, "timeNs@-": None, "energyJ@64": 0.5}, {"timeNs": 40, "energyJ": 1},
                             {"timeNs": 0.01, "energyJ": 0.2})
    lines = (line("P1", 662.0), line("P2", 400.0), line("P2", 1.0, op="OP2"), line("P3", 500.0, key=256), line("P9", 1.0))
    return PrimitivesTable(("timeNs@64", "timeNs@-", "energyJ@64"), ("timeNs", "energyJ"), lines)


def read(text, has=(), lacks=(), count=None, head=None, within=None):
    """What a row reads of a message (narrowed to the text between within's two markers): the has parts it holds, the lacks parts it
    holds, how often each count key occurs, its first len(head) characters."""
    if within:
        text = text.split(within[0], 1)[1].split(within[1], 1)[0]
    got = {"has": [p for p in has if p in text], "lacks": [p for p in lacks if p in text]}
    if count:
        got["count"] = {k: text.count(k) for k in count}
    if head is not None:
        got["head"] = text[:len(head)]
    return got


LONE = dossier(file="src/Lone.kt", options=())
STAYING = UnitDossiers(linked(A, LONE), (A,), (Stay(LONE.key, LONE.current, "no_alternative"),),
                       (PairInterop("TypeA|ALG-A/MODE-X|P1", "TypeA|ALG-A/MODE-X|P2", "pass"),))
PAIRED = UnitDossiers(linked(A, C), (A, C))
SAME = dossier(line=12, call="Engine.other")
UNKNOWN_SIZE = dataclasses.replace(A, scope=dataclasses.replace(A.scope, inputSize=None))
WARNED = ("cpu_not_locked: clocks float",)

# id, the message, what the row reads of it (as read takes it)
MESSAGES = [
    ("the-members-that-stay-and-each-inverse-pair-s-interop", lambda: render(STAYING),
     {"has": ["UNIT of 2 members: S1, S2", "STAYS (no option; these members keep what they use)",
              "  S2: current TypeA|ALG-A/MODE-X|P1 | reason no_alternative", "    S1 R1 with S2 current: interop pass",
              "    every other choice: interop not_planned", "MEMBER S1"], "lacks": ["MEMBER S2"]}),
    ("a-unit-is-one-message-showing-every-member-and-its-links", lambda: render(PAIRED, candidates=unit_candidates(PAIRED, GENERIC_MODE, "drop-in")),
     {"has": ["UNIT of 2 members: S1, S2", "S1 inverse S2 (key): lines 3, 20 | lines 3, 21", "MEMBER S1", "MEMBER S2", "src/Box.kt", "src/Pair.kt"],
      "count": {"CANDIDATES": 1}}),
    ("same-function-source-is-shown-once-in-a-unit", lambda: render(UnitDossiers(linked(A, SAME), (A, SAME))),
     {"has": ["FUNCTION SOURCE: as S1"], "count": {" BEGIN": 1}}),
    ("the-current-and-option-lines-in-the-display-units-of-the-selected-metrics-only",
     lambda: render(item(A), PerfMode(("latency", "throughput")), _table(), DisplayUnits()),
     {"within": ("MEASURED", "FUNCTION SOURCE"), "has": ["latency ms/op, throughput MB/s", "latency@64 | throughput@64 | timeNs n | timeNs cv",
                                                         "  current | OP1 | 128 | WARM | accepted | 0.000662 | 96.68 | 40 | 0.010",
                                                         "  R1 | OP1 | 128 | WARM | accepted | 0.0004 | 160 | 40 | 0.010"],
      "lacks": ["OP2", "P9", "R2", "energyJ"]}),
    ("the-run-warnings-reach-the-message", lambda: render(item(A), warnings=WARNED),
     {"head": "RUN WARNINGS:\n  - cpu_not_locked: clocks float\n\nPERFMODE generic | rule overall"}),
    ("a-site-of-unknown-input-size-has-no-nearest-configuration", lambda: render(item(UNKNOWN_SIZE)),
     {"has": ["every measured input size (this site's is unknown)"], "lacks": ["nearest"]}),
]


@pytest.mark.parametrize("message, reads", [pytest.param(*row[1:], id=row[0]) for row in MESSAGES])
def test_message(message, reads):
    want = {"has": reads.get("has", []), "lacks": [], **{k: reads[k] for k in ("count", "head") if k in reads}}
    assert read(message(), **reads) == want


def moved_line(table):
    return PrimitivesTable(table.columns, table.metrics, (dataclasses.replace(table.lines[0], medians={"timeNs@64": 1.0}),) + table.lines[1:])


def moved_link(u):
    return dataclasses.replace(u, unit=dataclasses.replace(u.unit, links=(dataclasses.replace(u.unit.links[0], kind="shared_key", via="field"),)))


# id, two things a decision is made on -> how many distinct ones they are
@pytest.mark.parametrize("pair, distinct", [
    pytest.param(lambda: (evidence(item(A), GENERIC_MODE, _table()), evidence(item(A), GENERIC_MODE, moved_line(_table()))), 2,
                 id="a-changed-primitives-line-is-new-evidence"),
    pytest.param(lambda: tuple(render(item(A), GENERIC_MODE, _table(), units) for units in (DisplayUnits(), DisplayUnits("ns"))), 2,
                 id="a-display-unit-changes-the-message"),
    pytest.param(lambda: (evidence(PAIRED, GENERIC_MODE), evidence(moved_link(PAIRED), GENERIC_MODE)), 2, id="a-changed-link-is-new-evidence"),
    pytest.param(lambda: (evidence(item(A), GENERIC_MODE, warnings=WARNED), evidence(item(A), GENERIC_MODE)), 2,
                 id="the-run-warnings-are-evidence"),
])
def test_evidence(pair, distinct):
    assert len(set(pair())) == distinct
