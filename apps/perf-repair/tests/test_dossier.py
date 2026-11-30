"""The dossier builder: which group members are a scope's options, their estimates and pins, or why a scope has none; the
validators against a hand edit; the units; the command on a recorded run; the provider a default site is on."""
import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from dossier_data import GROUPS, M, PARAMS, ROWS, build, failing, scope
from helpers import measured_alike, QUIET, row, summary
from testkit.flows.perf_repair.names import ANY_EVIDENCE
from testkit.flows.perf_repair.names import TIMING

from perfrepair.catalog.bundled_providers import BundledCatalog, BundledRow
from perfrepair.catalog.screening import SCREENING, PlatformRule
from perfrepair.check.run import validate_run
from perfrepair.dto.dossier import PROVIDER_HELD_KEY, Dossier, reason_code
from perfrepair.dto.lifecycle import Lifecycle, Step
from perfrepair.dto.perf_mode import PerfMode
from perfrepair.dto.screen import Verdict
from perfrepair.dto.unit import Link, Unit, unit_id
from perfrepair.repair.dossier import dossier
from perfrepair.result.configurations import config_of, estimates
from perfrepair.result.dossier import build_dossiers
from perfrepair.result.provider_path import SiteProviders, site_providers
from perfrepair.result.unit_dossiers import by_unit
from perfrepair.screen.catalog import load_catalog, screening_catalog
from perfrepair.validation.dossiers.against_run import validate_dossiers
from perfrepair.validation.dossiers.dossier import check_dossier
from perfrepair.validation.dossiers.units import validate_dossier_units

F = Path(__file__).parent / "fixtures"
DEMO = F / "app_results" / "demo"


def verdicts_of(**by_provider):
    """P1..P5 accepted under their own names unless a (status, canonical) is given."""
    names = {"P1": "ALG-A", "P2": "ALG-A", "P3": "ALG-A", "P4": "ALG-A", "P5": "ALG-L"}
    out = {}
    for v in GROUPS["items"].values():
        provider = v["qualified"].split("|")[2]
        status, canonical = by_provider.get(provider, ("accepted", names[provider]))
        out[v["qualified"]] = Verdict(status, "r", "S", canonical)
    return out


MIXED = {"groups": [{"id": "g", "members": [1, 2]}],
         "items": {"1": {"qualified": "MessageDigest|SHA-512|P", "group": "g", "runs": True},
                   "2": {"qualified": "MessageDigest|SHA-256|BC", "group": "g", "runs": True}},
         "interop": {"status": "not_run", "pairs": []}}
MIXED_SCOPE = replace(scope(provider="P", algorithm="SHA-512"), engineType="MessageDigest", keySize=None, inputSize=None)
MIXED_ROWS, MIXED_M = measured_alike([v["qualified"] for v in MIXED["items"].values()])


def mixed(target_sdk):
    screen = {1: Verdict("accepted", "r", "S", "SHA-512"), 2: Verdict("accepted", "r", "S", "SHA-256")}
    verdicts = load_catalog(SCREENING).handler().app_verdicts(MIXED, screen, target_sdk)
    return {"groups": MIXED, "rows": MIXED_ROWS, "measurements": MIXED_M, "verdicts": verdicts, "perf": ANY_EVIDENCE}


OP2_ROWS = ROWS[:4] + [replace(row("c2", "P1", input_size=64, operation="OP2"), parameters=PARAMS),
                       replace(row("o2", "P2", input_size=64, operation="OP2"), parameters={**PARAMS, "ivBytes": 16})]
OP2_M = {**M, "c2": {"timeNs": summary(100), "allocationCount": None}, "o2": {"timeNs": summary(50), "allocationCount": None}}
SPELLING = {**GROUPS, "items": {**GROUPS["items"], "2": {"qualified": "TypeA|ALG_128-A|P1", "group": "g", "runs": True}}}
BY_NAME = {v["qualified"]: Verdict("accepted", "r", canonical=v["qualified"].split("|")[1].upper()) for v in GROUPS["items"].values()}
IDLE = {**GROUPS, "items": {k: {**v, "runs": k == "1"} for k, v in GROUPS["items"].items()}}
UNPLANNED = {**GROUPS, "interop": {"status": "checked", "pairs": GROUPS["interop"]["pairs"][:1]}}
HELD = Lifecycle("partially_bounded", ("field", "depth1"), "field", (Step("use", "f", 3, "depth1"),))
FIXED_SCOPE = replace(scope(), lifecycle=HELD, pattern="fixed", patternReason="held_in_field", patternLines=(2, 3))
BOTH = ([replace(r, rowId=f"{r.rowId}_fixed", variant="fixed", perCall="operation") for r in ROWS]
        + [replace(r, rowId=f"{r.rowId}_notFixed", perCall="getInstanceInitAndOperation") for r in ROWS])
MB = {**{f"{k}_notFixed": v for k, v in M.items()}, **{f"{k}_fixed": v for k, v in M.items()},
      "o64_fixed": {"timeNs": summary(50), "allocationCount": summary(12)}}
PAIR = [r for r in ROWS if r.rowId in ("c64", "o64")]


def energy(c, o):
    return {"c64": {"timeNs": summary(100), "energyJ": replace(summary(10), kind=c)},
            "o64": {"timeNs": summary(80), "energyJ": replace(summary(5), kind=o)}}


def sessions(drift):
    return [replace(r, session="delta-1", drift=drift) if r.provider == "P2" else r for r in ROWS]


def options(doc):
    return [(o["alias"], o["item"]) for d in doc["dossiers"] for o in d["options"]]


def round_trip_changes(doc):
    """The keys whose value a from_json/to_json round trip changes or adds."""
    again = Dossier.from_json(doc).to_json()
    return sorted(k for k in doc.keys() | again.keys() if doc.get(k) != again.get(k))


def reasons(doc):
    return [n["reason"] for n in doc["noOptions"]]


def option(doc, n=0):
    return doc["dossiers"][0]["options"][n]


def p2(doc):
    return next(o for o in doc["dossiers"][0]["options"] if o["item"] == "TypeA|ALG-A|P2")


def metric(found, name):
    return next(e for e in found["estimates"] if e["metric"] == name)


def first_estimates(doc):
    parsed = Dossier.from_json(doc["dossiers"][0])
    time = next(e for e in parsed.options[0].estimates if e.metric == "timeNs")
    alloc = next(e for e in parsed.options[0].estimates if e.metric == "allocationCount")
    return (parsed.current, parsed.source, [(o.alias, o.item) for o in parsed.options], parsed.options[0].pins,
            (time.ratio, time.configuration, time.n, time.pImprove > 0.99), (alloc.ratio, alloc.pImprove < 0.01))


def time_of(doc):
    parsed = Dossier.from_json(doc["dossiers"][0])
    return next(e for e in parsed.options[0].estimates if e.metric == "timeNs").ratio, parsed.perCall


def ALL(s):
    return [s]


# id, the scopes, the build's knobs, the read of the document, its value, the run validator agrees (validate_dossiers holds none)
OPTIONS = [
    ("options-are-the-runnable-other-members-with-estimates-at-the-nearest-size", [scope()], {"perf": ANY_EVIDENCE}, first_estimates,
     ("TypeA|ALG-A|P1", "void f() {\n  TypeA.getInstance(\"ALG-A\", \"P1\");\n}", [("R1", "TypeA|ALG-A|P2"), ("R2", "TypeA|alg-a-alias|P3")],
      {"ivBytes": 16}, (0.8, "OP1 key 128 input 64 WARM", 50, True), (1.2, True)), False),
    ("a-same-parameter-option-has-nothing-to-pin", [scope()], {},
     lambda d: (option(d, 1)["item"], option(d, 1)["pins"], [e["metric"] for e in option(d, 1)["estimates"]]),
     ("TypeA|alg-a-alias|P3", {}, ["timeNs"]), False),
    ("no-shared-configuration-leaves-no-estimate", [scope(key_size=256)], {"perf": ANY_EVIDENCE},
     lambda d: (d["dossiers"], [r.split(":")[0] for r in reasons(d)]), ([], ["no_evidence"]), True),
    ("a-one-run-measurement-is-no-estimate", [scope()], {"measurements": {**M, "c64": {"timeNs": summary(100, n=1), "allocationCount": None}}},
     lambda d: (d["dossiers"], [reason_code(r) for r in reasons(d)]), ([], ["no_evidence"]), True),
    ("scopes-without-options-say-why", [scope(provider=None, resolution="unresolved_provider"), scope(provider="P9", line=1),
                                         scope(algorithm="ALG-L", line=3), scope(provider="Elsewhere", line=5, resolution="not_on_device")], {},
     lambda d: (d["dossiers"], reasons(d)), ([], ["unresolved", "not_grouped", "no_alternative", "not_on_device"]), True),
    ("only-the-selected-metrics-are-estimated-and-an-option-without-one-is-dropped", [scope()],
     {"perf": PerfMode.parse(["memAlloc"]), "measurements": {**M, "o64": {"timeNs": summary(80), "allocationCount": summary(8)}}},
     lambda d: (d["perfMode"], options(d), [e["metric"] for e in option(d)["estimates"]]), (["memAlloc"], [("R1", "TypeA|ALG-A|P2")], ["allocationCount"]), True),
    ("a-selected-metric-no-option-has-is-a-static-no-evidence-never-a-proxy", [scope()], {"perf": PerfMode.parse(["energy", "latency"])},
     lambda d: (d["dossiers"], reasons(d)), ([], ["no_evidence: energyJ"]), True),
    ("the-document-lists-the-selected-metrics-the-run-measured", [scope()], {}, lambda d: d["measured"], ["timeNs"], True),
    ("each-option-carries-its-pairs-interop-status", [scope()], {}, lambda d: [o["interop"] for o in d["dossiers"][0]["options"]],
     ["pass", "not_checkable"], True),
    ("a-pair-not-in-the-plan-is-not-planned", [scope()], {"groups": UNPLANNED}, lambda d: [o["interop"] for o in d["dossiers"][0]["options"]],
     ["pass", "not_planned"], False),
    ("a-failed-pair-is-never-an-option", [scope()], {"groups": failing("fail", "pass")},
     lambda d: [(o["alias"], o["item"], o["interop"]) for o in d["dossiers"][0]["options"]], [("R1", "TypeA|alg-a-alias|P3", "pass")], True),
    ("a-scope-whose-every-option-failed-interop-has-no-options", [scope()], {"groups": failing("fail", "fail")},
     lambda d: (d["dossiers"], reasons(d)), ([], ["interop_failed"]), True),
    ("an-unknown-key-size-takes-every-measured-key-size-so-pins-are-known", [scope(key_size=None)], {},
     lambda d: [o["pins"] for o in d["dossiers"][0]["options"]], [{"ivBytes": 16}, {}], False),
    ("a-platform-deprecated-target-of-the-current-algorithm-stays-an-option", [scope()],
     {"verdicts": verdicts_of(P1=("platform_deprecated", "ALG-A"), P2=("platform_deprecated", "ALG-A"), P3=("platform_deprecated", "ALG-A"))},
     lambda d: [(o["item"], o["screen"]) for o in d["dossiers"][0]["options"]],
     [("TypeA|ALG-A|P2", "platform_deprecated"), ("TypeA|alg-a-alias|P3", "platform_deprecated")], True),
    ("a-broken-target-is-never-an-option", [scope()], {"verdicts": verdicts_of(P2=("broken", "ALG-X"))},
     lambda d: [(o["item"], o["screen"]) for o in d["dossiers"][0]["options"]], [("TypeA|alg-a-alias|P3", "accepted")], True),
    ("a-platform-deprecated-target-of-an-accepted-current-is-never-an-option", [scope()],
     {"verdicts": verdicts_of(P2=("platform_deprecated", "ALG-A"))},
     lambda d: [(o["item"], o["screen"]) for o in d["dossiers"][0]["options"]], [("TypeA|alg-a-alias|P3", "accepted")], True),
    ("a-scope-left-only-deprecated-targets-says-deprecated-only-before-interop", [scope()],
     {"groups": failing("fail", "fail"), "verdicts": verdicts_of(P2=("broken", "ALG-X"), P3=("broken", "ALG-Y"))},
     lambda d: (d["dossiers"], reasons(d)), ([], ["deprecated_only"]), True),
    ("a-scope-whose-members-never-ran-says-none-available", [scope()],
     {"groups": IDLE, "verdicts": verdicts_of(P2=("broken", "ALG-X"), P3=("broken", "ALG-Y"))}, reasons, ["none_available"], False),
    ("target-sdk-27-keeps-a-platform-deprecated-target", [MIXED_SCOPE], mixed(27),
     lambda d: ([(o["item"], o["screen"]) for x in d["dossiers"] for o in x["options"]], reasons(d)),
     ([("MessageDigest|SHA-256|BC", "accepted")], []), True),
    ("target-sdk-28-drops-it", [MIXED_SCOPE], mixed(28), lambda d: (options(d), reasons(d)), ([], ["deprecated_only"]), True),
    ("target-sdk-34-drops-it", [MIXED_SCOPE], mixed(34), lambda d: (options(d), reasons(d)), ([], ["deprecated_only"]), True),
    ("a-lifecycle-with-no-real-use-is-a-static-no-option", [replace(scope(), lifecycle=Lifecycle("no_real_use", binding="discarded"))], {},
     lambda d: (d["dossiers"], reasons(d)), ([], ["no_real_use"]), True),
    ("estimates-cover-only-the-operations-the-lifecycle-performs-and-pins-stay",
     [replace(scope(), lifecycle=Lifecycle("bounded", binding="local", operations=("OP2",)))], {"rows": OP2_ROWS, "measurements": OP2_M},
     lambda d: ({e["configuration"] for e in option(d)["estimates"]}, option(d)["pins"]), ({"OP2 key 128 input 64 WARM"}, {"ivBytes": 16}), False),
    ("a-lifecycle-of-unknown-operations-takes-every-operation", [replace(scope(), lifecycle=Lifecycle("bounded", binding="local"))],
     {"rows": OP2_ROWS, "measurements": OP2_M}, lambda d: {e["configuration"] for e in option(d)["estimates"]},
     {"OP1 key 128 input 64 WARM", "OP2 key 128 input 64 WARM"}, False),
    ("another-spelling-of-the-current-engine-is-not-offered-and-says-same-engine", [scope()],
     {"groups": SPELLING, "verdicts": {v["qualified"]: Verdict("accepted", "r", canonical="ALG-A") for v in SPELLING["items"].values()},
      "rows": [r for r in ROWS if r.provider != "P2"]},
     lambda d: ([o for _, o in options(d)], [(n["item"], n["reasons"]) for n in d["notOffered"]]),
     (["TypeA|alg-a-alias|P3"], [("TypeA|ALG_128-A|P1", ["same_engine"])]), True),
    ("a-default-site-reaches-another-provider-of-the-same-name-by-order", [scope(resolution="default")], {"verdicts": BY_NAME},
     lambda d: {o["item"]: (o["track"], o["needsReview"]) for o in d["dossiers"][0]["options"]},
     {"TypeA|ALG-A|P2": ("provider_path", ["resolved_by_order"]), "TypeA|alg-a-alias|P3": ("recommendation", ["resolved_by_order"])}, False),
    ("a-named-site-reaches-it-without-review", [scope()], {"verdicts": BY_NAME}, lambda d: (option(d)["track"], option(d)["needsReview"]),
     ("provider_path", []), False),
    ("an-option-missing-some-metrics-is-still-weighed-under-generic", [scope()],
     {"perf": ANY_EVIDENCE, "measurements": {**M, "o64": {"timeNs": summary(80)}}}, lambda d: [e["metric"] for e in p2(d)["estimates"]],
     ["timeNs"], False),
    ("an-option-with-no-measurement-never-reaches-the-model", [scope()], {"perf": ANY_EVIDENCE, "rows": ROWS[:2]},
     lambda d: (d["dossiers"], reasons(d)), ([], ["no_evidence: timeNs, allocationCount, energyJ"]), False),
    ("a-current-primitive-never-measured-is-a-coded-no-options-reason", [scope()], {"perf": ANY_EVIDENCE, "rows": ROWS[2:]},
     lambda d: (d["dossiers"], reasons(d)[0]), ([], "current_not_measured"), False),
    ("two-sessions-show-in-the-dossier-and-keep-their-estimate", [scope()], {"perf": ANY_EVIDENCE, "rows": sessions(False)},
     lambda d: (p2(d)["needsReview"], [e["metric"] for e in p2(d)["estimates"]]), (["cross_session"], ["timeNs", "allocationCount"]), False),
    ("a-drifted-session-gives-no-estimate-across-sessions", [scope()], {"perf": ANY_EVIDENCE, "rows": sessions(True)},
     lambda d: [o for _, o in options(d) if o.endswith("P2")], [], False),
    ("each-scope-reads-only-its-patterns-variant", [scope()], {"rows": BOTH, "measurements": MB}, time_of, (0.8, ("getInstanceInitAndOperation",)), False),
    ("a-fixed-scope-reads-the-fixed-variant", [FIXED_SCOPE], {"rows": BOTH, "measurements": MB}, time_of, (0.5, ("operation",)), False),
    ("a-scope-whose-variant-was-not-measured-has-no-options", [FIXED_SCOPE], {}, lambda d: (d["dossiers"], reasons(d)),
     ([], ["variant_not_measured"]), True),
    ("two-estimated-energy-sides-give-a-labelled-estimate", [scope()], {"rows": PAIR, "measurements": energy("estimated", "estimated"), "perf": ANY_EVIDENCE},
     lambda d: (metric(p2(d), "energyJ")["kind"], metric(p2(d), "energyJ")["configuration"], metric(p2(d), "energyJ")["ratio"],
                p2(d).get("noEstimates"), metric(p2(d), "timeNs").get("kind")), ("estimated", "OP1 key 128 input 64 WARM, estimated", 0.5, None, None), False),
    ("two-measured-energy-sides-are-unlabelled", [scope()], {"rows": PAIR, "measurements": energy("measured", "measured"), "perf": ANY_EVIDENCE},
     lambda d: (metric(p2(d), "energyJ")["kind"], metric(p2(d), "energyJ")["configuration"]), ("measured", "OP1 key 128 input 64 WARM"), False),
    ("energy-sides-of-different-kinds-have-no-energy-estimate-and-say-why", [scope()],
     {"rows": PAIR, "measurements": energy("measured", "estimated"), "perf": ANY_EVIDENCE},
     lambda d: ([e["metric"] for e in p2(d)["estimates"]], [(n["metric"], n["reason"]) for n in p2(d)["noEstimates"]],
                round_trip_changes(d["dossiers"][0]),
                check_dossier(d["dossiers"][0], "app", PerfMode(("latency", "energy")))[1]),
     (["timeNs"], [("energyJ", "energy_kinds_differ")], [], []), False),
    ("a-zero-median-current-has-no-estimate-and-says-why", [scope()],
     {"rows": PAIR, "perf": ANY_EVIDENCE, "measurements": {"c64": {"timeNs": summary(100), "allocationCount": summary(0, spread=0)},
                                                           "o64": {"timeNs": summary(80), "allocationCount": summary(3)}}},
     lambda d: ([(n["metric"], n["reason"]) for n in p2(d)["noEstimates"]], check_dossier(d["dossiers"][0], "app", PerfMode(("latency", "memAlloc")))[1]),
     ([("allocationCount", "zero_median")], []), False),
]


@pytest.mark.parametrize("scopes, knobs, read, value, valid", [pytest.param(*row[1:], id=row[0]) for row in OPTIONS])
def test_options(tmp_path, scopes, knobs, read, value, valid):
    doc = build(scopes, tmp_path, **knobs)
    assert read(doc) == value
    assert json.dumps(doc) == json.dumps(build(scopes, tmp_path, **knobs))
    if valid:
        assert validate_dossiers(doc, scopes, knobs.get("groups", GROUPS), knobs.get("verdicts")) == []


def test_a_drifted_side_is_no_estimate_with_its_reason():
    p1, drifted = ROWS[0], sessions(True)[2]
    config = config_of(p1)
    found, absent = estimates([config], {config: p1}, {config: drifted}, M, ("timeNs",))
    assert found == () and [n.reason for n in absent] == ["setup_drift"]


# id, the build's knobs, the raise
REFUSED = [
    ("a-row-without-parameters", {"rows": ROWS[:4] + [row("a64", "P3", algorithm="alg-a-alias", input_size=64)]}, "missing_parameters: rows a64"),
    ("groups-without-an-interop-section", {"groups": {k: v for k, v in GROUPS.items() if k != "interop"}}, "no interop section"),
]


@pytest.mark.parametrize("knobs, refusal", [pytest.param(*row[1:], id=row[0]) for row in REFUSED])
def test_refused(tmp_path, knobs, refusal):
    with pytest.raises(ValueError, match=refusal):
        build([scope()], tmp_path, **knobs)


def set_option(key, value, n=0):
    def edit(doc):
        doc["dossiers"][0]["options"][n][key] = value
    return edit


def add_estimate(doc):
    estimates_ = doc["dossiers"][0]["options"][0]["estimates"]
    estimates_.append({**estimates_[0], "metric": "timeNs"})


def without_interop(doc):
    del doc["dossiers"][0]["options"][0]["interop"]


def reason_to(reason):
    return lambda doc: doc.update(noOptions=[{**n, "reason": reason} for n in doc["noOptions"]])


NO_INTEROP = {k: v for k, v in GROUPS.items() if k != "interop"}

# id, the scopes, the build's knobs, the hand edit, the validator's (groups, verdicts[, scopes]) when not the build's, a substring of a problem
VALIDATOR = [
    ("a-pins-value-that-is-neither-an-object-nor-null", [scope()], {}, set_option("pins", "ivBytes=16"), None, "neither an object nor null"),
    ("an-estimate-outside-the-perf-mode", [scope()], {"perf": PerfMode.parse(["memAlloc"]),
                                                     "measurements": {**M, "o64": {"timeNs": summary(80), "allocationCount": summary(8)}}},
     add_estimate, None, "not one of the perfMode's"),
    ("a-measured-list-the-run-did-not-measure", [scope()], {}, lambda d: d.update(measured=["other"]), None, "measured"),
    ("a-foreign-option", [scope()], {}, set_option("item", "TypeA|ALG-L|P1"), None, "not another member"),
    ("a-missing-scope", [scope()], {}, lambda d: None, (GROUPS, None, [scope(), scope(line=3)]),
     f"{scope(line=3).id}: neither a dossier nor in noOptions"),
    ("groups-without-an-interop-section", [scope()], {}, lambda d: None, (NO_INTEROP, None), ""),
    ("an-interop-not-one-of-the-statuses", [scope()], {}, set_option("interop", "maybe"), None, "interop 'maybe' is not one of"),
    ("a-failed-interop", [scope()], {}, set_option("interop", "fail"), None, "interop fail; a failed pair is never an option"),
    ("an-interop-other-than-groups-json", [scope()], {}, set_option("interop", "not_run"), None, "interop not_run is not the groups.json status pass"),
    ("an-option-without-interop-does-not-parse", [scope()], {}, without_interop, None, "does not parse into Dossier"),
    ("an-option-that-lowers-the-status-screen", [scope()], {"verdicts": verdicts_of()}, lambda d: None,
     (GROUPS, verdicts_of(P2=("broken", "ALG-X"))), "R1: screen 'accepted' is not this app's status 'broken'"),
    ("an-option-that-lowers-the-status-refusal", [scope()], {"verdicts": verdicts_of()}, lambda d: None,
     (GROUPS, verdicts_of(P2=("broken", "ALG-X"))), "R1: TypeA|ALG-A|P2 is broken, refused as a target of TypeA|ALG-A|P1"),
    ("a-screen-without-screen-json", [scope()], {"verdicts": verdicts_of()}, lambda d: None, (GROUPS, None), "without screen.json"),
    ("a-no-real-use-scope-given-another-reason", [replace(scope(), lifecycle=Lifecycle("no_real_use", binding="discarded"))], {},
     reason_to("no_alternative"), None, "no_real_use"),
]


@pytest.mark.parametrize("scopes, knobs, edit, against, problem", [pytest.param(*row[1:], id=row[0]) for row in VALIDATOR])
def test_validator(tmp_path, scopes, knobs, edit, against, problem):
    doc = build(scopes, tmp_path, **knobs)
    edit(doc)
    groups, verdicts, against_scopes = (*against, scopes)[:3] if against else (knobs.get("groups", GROUPS), knobs.get("verdicts"), scopes)
    found = validate_dossiers(doc, against_scopes, groups, verdicts)
    assert found and any(problem in p for p in found), found


def unit(*ids, kind="shared_key"):
    return Unit(unit_id("app", list(ids)), tuple(ids), tuple(
        Link(kind, a, b, (1,), (1,), "field" if kind == "shared_key" else "key") for a, b in zip(ids, ids[1:])))


HAS, LACKS, LONE, SAME = scope(), scope(line=30, algorithm="ALG-NONE"), scope(line=30, algorithm="ALG-L"), scope(line=40)
HELD_CONTRACT = {**GROUPS, "items": {**GROUPS["items"], "5": {**GROUPS["items"]["5"], "keyContract": "provider_held"}}}
STORED = replace(LACKS, keySource="keystore")


def dossier_ids(doc):
    return [d["scope"]["id"] for d in doc["dossiers"]]


def lost_units(doc):
    doc["units"] = []


def all_held(doc):
    doc["dossiers"] = []
    doc["noOptions"] = doc["noOptions"] + [{"scope": HAS.id, "reason": PROVIDER_HELD_KEY}]


# id, the scopes, the units, groups, the edit after by_unit (None: none), the read of the unit document, its value, the unit validator's
# problem (None: it and validate_dossiers hold none; []: it holds none; False: not asked)
# id, the scopes, the units, the groups, the read of the built dossiers, its value, and (the unit validator's, the run validator's) problems
UNITS = [
    ("a-member-without-options-stays-and-the-others-are-still-asked", [HAS, LACKS], [unit(HAS.id, LACKS.id)], GROUPS,
     lambda d: (dossier_ids(d), reasons(d), d["units"]),
     ([HAS.id], ["not_grouped"], [unit(HAS.id, LACKS.id).to_json() | {
         "stays": [{"scope": LACKS.id, "current": "TypeA|ALG-NONE|P1", "reason": "not_grouped"}], "pairs": []}]), ([], [])),
    ("an-inverse-link-carries-the-interop-of-every-two-items-its-sides-can-be-on", [HAS, LACKS], [unit(HAS.id, LACKS.id, kind="inverse")], GROUPS,
     lambda d: d["units"][0]["pairs"],
     [{"a": "TypeA|ALG-A|P2", "b": "TypeA|ALG-NONE|P1", "status": "not_planned"},
      {"a": "TypeA|ALG-NONE|P1", "b": "TypeA|alg-a-alias|P3", "status": "not_planned"}], ([], [])),
    ("an-inverse-link-of-the-same-engine", [HAS, SAME], [unit(HAS.id, SAME.id, kind="inverse")], GROUPS, lambda d: d["units"][0]["pairs"],
     [{"a": "TypeA|ALG-A|P2", "b": "TypeA|alg-a-alias|P3", "status": "not_planned"}],
     ([], [f"dossier {SAME.id}: line 40 outside 1..3"])),
    ("a-provider-held-key-on-any-member-keeps-every-member", [HAS, LONE], [unit(HAS.id, LONE.id)], HELD_CONTRACT,
     lambda d: (d["dossiers"], d["units"], {n["scope"]: n["reason"] for n in d["noOptions"]}),
     ([], [], {HAS.id: PROVIDER_HELD_KEY, LONE.id: "no_alternative"}), ([], [])),
    ("a-keystore-key-source-alone-is-a-declared-risk-not-a-keep", [HAS, STORED], [unit(HAS.id, STORED.id)], GROUPS, dossier_ids, [HAS.id], ([], [])),
    ("every-unit-with-a-member-with-options-is-asked", [HAS, LACKS], [unit(HAS.id), unit(LACKS.id)], GROUPS,
     lambda d: (d["units"], dossier_ids(d)), ([unit(HAS.id).to_json() | {"stays": [], "pairs": []}], [HAS.id]), ([], [])),
]


@pytest.mark.parametrize("scopes, units, groups, read, value, validated", [pytest.param(*row[1:], id=row[0]) for row in UNITS])
def test_units(tmp_path, scopes, units, groups, read, value, validated):
    doc = by_unit(build(scopes, tmp_path, groups=groups), units, scopes, groups)
    assert (read(doc), (validate_dossier_units(doc, units, scopes, groups), validate_dossiers(doc, scopes, groups, None))) == (value, validated)


# id, the scopes, the units, the groups, the hand edit of the built dossiers ("plain": the dossiers before units) -> the unit validator's problems
@pytest.mark.parametrize("scopes, units, groups, edit, problems", [
    pytest.param([HAS, LACKS], [unit(HAS.id, LACKS.id)], GROUPS, all_held,
                 [f"unit {unit(HAS.id, LACKS.id).id}: {HAS.id} is provider_held_key but no member's key is provider-held"], id="a-keep-no-key-contract-calls-for"),
    pytest.param([HAS, LONE], [unit(HAS.id, LONE.id)], HELD_CONTRACT, "plain",
                 [f"unit {unit(HAS.id, LONE.id).id}: {HAS.id} has a dossier although a member's key is provider-held"], id="a-dossier-a-held-key-keeps"),
    pytest.param([HAS, LACKS], [unit(HAS.id, LACKS.id)], GROUPS, lost_units,
                 ["units are not the units.json units with a member that has a dossier, their stays and pairs"], id="units-lost"),
])
def test_units_refused(tmp_path, scopes, units, groups, edit, problems):
    plain = build(scopes, tmp_path, groups=groups)
    doc = plain if edit == "plain" else by_unit(plain, units, scopes, groups)
    if callable(edit):
        edit(doc)
    assert validate_dossier_units(doc, units, scopes, groups) == problems


def demo(run, *names):
    app = run / "demo"
    app.mkdir(parents=True)
    for name in names:
        shutil.copy(DEMO / name, app / name)
    return app


def recorded(run):
    doc = dossier(run, "demo", F / "app", load_catalog(SCREENING), TIMING, **QUIET)
    [d] = doc["dossiers"]
    [found] = d["options"]
    time = metric(found, "timeNs")
    return (d["current"], d["source"].startswith("    byte[] seal("), found["item"], time["ratio"] < 0.4, time["pImprove"],
            set(reasons(doc)), validate_run(run, screening_catalog(None))["demo/dossiers.json"])


def target_sdks(run):
    packaged = load_catalog(SCREENING)
    rule = PlatformRule(28, None, "test rule", "S")
    handler = replace(packaged, screening=replace(packaged.screening, platform={("Fast", "Cipher", "AES/GCM/NOPADDING"): rule}))
    facts = json.loads((DEMO / "app.json").read_text())
    found = []
    for target_sdk in (27, 28):
        (run / "demo" / "app.json").write_text(json.dumps({**facts, "targetSdk": target_sdk}))
        doc = dossier(run, "demo", F / "app", handler, TIMING, **QUIET)
        found.append((set(reasons(doc)), len(doc["dossiers"])))
    return found


def older_scopes(run):
    scopes = run / "demo" / "scopes.json"
    scopes.write_text(scopes.read_text().replace('"schemaVersion": 6', '"schemaVersion": 4'))
    with pytest.raises(ValueError, match=r"^unsupported_schema_version: scopes.json: 4, this build reads 6$"):
        dossier(run, "demo", F / "app", load_catalog(SCREENING), TIMING, **QUIET)
    return True


# id, the demo app's files copied into the recorded run, the read, its value
COMMAND = [
    ("the-command-writes-dossiers-from-a-recorded-run", ("scopes.json", "app.json", "units.json"), recorded,
     ("Cipher|AES/GCM/NoPadding|Slow", True, "Cipher|AES/GCM/NoPadding|Fast", True, 1.0, {"unresolved", "no_alternative"}, [])),
    ("the-command-applies-the-apps-target-sdk-through-the-handler-it-is-given", ("scopes.json", "units.json"), target_sdks,
     [({"unresolved", "no_alternative"}, 1), ({"unresolved", "no_alternative", "deprecated_only"}, 0)]),
    ("a-scopes-json-of-another-schema-is-refused-never-read-with-defaults", ("scopes.json", "app.json", "units.json"), older_scopes, True),
]


@pytest.mark.parametrize("files, read, value", [pytest.param(*row[1:], id=row[0]) for row in COMMAND])
def test_command(run, files, read, value):
    demo(run, *files)
    assert read(run) == value


LIB = BundledCatalog({"g:lib": BundledRow("g:lib", "Lib", "x.Lib#make", "S", alias="P2")})


def registers(call, position):
    return {"bundled": [{"artifact": "g:lib", "providerName": "Lib"}],
            "registers": [{"file": "A.kt", "line": 1, "expr": "Lib.make()", "call": call, "position": position}]}


# id, how the app registers the shipped provider, the providers a site is on
SITE_PROVIDERS = [
    ("inserted-first-is-what-a-default-site-is-on", registers("insertProviderAt", "1"), SiteProviders({"Lib": "P2"}, "P2")),
    ("added-moves-no-default-site", registers("addProvider", None), SiteProviders({"Lib": "P2"}, None)),
    ("inserted-at-another-position-moves-no-default-site", registers("insertProviderAt", "3"), SiteProviders({"Lib": "P2"}, None)),
]


@pytest.mark.parametrize("app, providers", [pytest.param(*row[1:], id=row[0]) for row in SITE_PROVIDERS])
def test_site_providers(app, providers):
    assert site_providers({"P2": "g:lib"}, app, LIB) == providers


def test_a_shipped_provider_first_is_the_current_of_a_default_site_and_the_platform_its_path(tmp_path):
    (tmp_path / "A.java").write_text("void f() {\n  TypeA.getInstance(\"ALG-A\", \"P1\");\n}\nvoid g() {}\n")
    faster = {**M, "c64": M["o64"], "o64": M["c64"]}
    found = []
    for s, providers in ((scope(resolution="default"), SiteProviders({"Lib": "P2"}, "P2")),
                         (replace(scope(resolution="default"), provider="Lib", resolution="not_on_device"), SiteProviders({"Lib": "P2"}))):
        d = build_dossiers("app", [s], {"bundled": []}, GROUPS, ROWS, faster, tmp_path, None, TIMING, None, {"P1", "P2", "P3"}, providers)["dossiers"][0]
        found.append((d["current"], "TypeA|ALG-A|P1" in [o["item"] for o in d["options"]], ["resolved_by_order" in o["needsReview"] for o in d["options"]]))
    assert found == [("TypeA|ALG-A|P2", True, [True] * len(found[0][2])), ("TypeA|ALG-A|P2", True, [False] * len(found[1][2]))]
