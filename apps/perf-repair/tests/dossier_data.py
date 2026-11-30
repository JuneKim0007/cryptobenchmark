"""Fake dossier inputs: a group of four members and a lone one, their rows and measurements; fake names only."""
from dataclasses import replace

from helpers import row, summary
from testkit.flows.perf_repair.names import ANY_EVIDENCE
from testkit.flows.perf_repair.names import TIMING

from perfrepair.dto.site import Scope, scope_id
from perfrepair.result.dossier import build_dossiers

PARAMS = {"mode": "GCM", "tagBits": 128, "ivBytes": 12}
GROUPS = {"groups": [{"id": "g", "members": [1, 2, 3, 4]}, {"id": "lone", "members": [5]}],
          "items": {"1": {"qualified": "TypeA|ALG-A|P1", "group": "g", "runs": True},
                    "2": {"qualified": "TypeA|ALG-A|P2", "group": "g", "runs": True},
                    "3": {"qualified": "TypeA|alg-a-alias|P3", "group": "g", "runs": True},
                    "4": {"qualified": "TypeA|ALG-A|P4", "group": "g", "runs": False},
                    "5": {"qualified": "TypeA|ALG-L|P1", "group": "lone", "runs": True}},
          "interop": {"status": "checked", "pairs": [
              {"id": 1, "group": "g", "a": "TypeA|ALG-A|P1", "b": "TypeA|ALG-A|P2", "result": "pass", "reason": ""},
              {"id": 2, "group": "g", "a": "TypeA|ALG-A|P1", "b": "TypeA|alg-a-alias|P3", "result": "not_checkable",
               "reason": "no shared key size"}]}}
ROWS = [replace(row("c64", "P1", input_size=64), parameters=PARAMS),
        replace(row("c4k", "P1", input_size=4096), parameters=PARAMS),
        replace(row("o64", "P2", input_size=64), parameters={**PARAMS, "ivBytes": 16}),
        replace(row("o4k", "P2", input_size=4096), parameters={**PARAMS, "ivBytes": 16}),
        replace(row("a64", "P3", algorithm="alg-a-alias", input_size=64), parameters=PARAMS)]
M = {"c64": {"timeNs": summary(100), "allocationCount": summary(10)}, "c4k": {"timeNs": summary(900), "allocationCount": None},
     "o64": {"timeNs": summary(80), "allocationCount": summary(12)}, "o4k": {"timeNs": summary(950), "allocationCount": None},
     "a64": {"timeNs": summary(99, spread=30.0), "allocationCount": None}}


def scope(provider="P1", algorithm="ALG-A", resolution="explicit", input_size=100, key_size=128, line=2):
    return Scope(scope_id("app", "A.java", "f", line, "TypeA.getInstance"), "app", "A.java", line, "TypeA.getInstance",
                 "f", 1, 3, "TypeA", algorithm, provider, resolution, key_size, input_size)


def build(scopes, tmp_path, app_doc=None, rows=ROWS, measurements=M, groups=GROUPS, verdicts=None, perf=None):
    perf = perf or (TIMING if rows else ANY_EVIDENCE)
    (tmp_path / "A.java").write_text("void f() {\n  TypeA.getInstance(\"ALG-A\", \"P1\");\n}\nvoid g() {}\n")
    return build_dossiers("app", scopes, app_doc or {"bundled": []}, groups, rows, measurements, tmp_path, verdicts, perf)


def failing(*results):
    pairs = [{**p, "result": r, "reason": r} for p, r in zip(GROUPS["interop"]["pairs"], results)]
    return {**GROUPS, "interop": {"status": "checked", "pairs": pairs}}
