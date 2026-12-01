"""log/details/primitives_missing.yaml: the writer, its reasons, the pointer line, and the host's bundled step on the fake pipeline."""
import json

import pytest
import yaml
from testkit.flows.perf_repair.names import CONSCRYPT, SHA
from testkit.flows.perf_repair.targets import flow_targets, target

from cryptobench.shared.paths import AppTree, GroupingTree, RunTree
from perfrepair.device import missing_rows
from perfrepair.guide.command import main as guide
from perfrepair.device.missing_rows import (
    bundled_rows,
    measured_rows,
    not_screened_rows,
    site_rows,
    variant_rows,
)
from perfrepair.device.primitives_missing import MissingList
from perfrepair.dto.bundled import (
    APPLY,
    BundledPolicy,
    Coordinate,
    MissingProvider,
    Suggestion,
    Suggestions,
)
from perfrepair.dto.primitives_missing import (
    BUNDLED_MISSING,
    HOST_CANNOT_BUILD,
    SKIPPED,
    STOPPED,
    MissingRow,
    pointer_line,
)
from perfrepair.dto.site import SITES_SCHEMA_VERSION
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.log.events_read import read_events
from perfrepair.result.primitives import NotScreened, build_table
from cryptobench.shared.errors import policy
from cryptobench.shared.errors.glossary import STOP
from cryptobench.shared.stop.codes import CODES


def row(primitive="Cipher AES", provider="P", reason="not_on_device", apps=("a",), sites=1, action=SKIPPED):
    return MissingRow(primitive, provider, reason, apps, sites, action, (), "do it")


def listed(device):
    return yaml.safe_load((RunTree(device).log.primitives_missing).read_text())


def site(resolution, engine="Cipher", algorithm="AES", provider=None, missing=None):
    return {"engineType": engine, "resolution": resolution, "resolvedProvider": provider, "resolvedAlgorithm": algorithm,
            "canonicalAlgorithm": algorithm, "missing": missing}


def app_files(device, sites, facts=None, app="a"):
    paths = AppTree(device, app)
    paths.root.mkdir(parents=True, exist_ok=True)
    write_json(paths.sites, {"schemaVersion": SITES_SCHEMA_VERSION, "app": app, "sites": sites})
    write_json(paths.facts, facts or {})


ADD_PROVIDERS = "add the providers to providers.bundled in global.yaml, or set device.bundled.fromApps"
BC_ROW = ("bundled_missing", ["org.bouncycastle:bcprov-jdk18on:1.78"],
          "harness duplicate_name: the provider registers Cipher.AES and the alias RIJNDAEL for it; to be fixed in the harness; "
          f"{ADD_PROVIDERS}")
CONSCRYPT_ROW = ("host_cannot_build", [CONSCRYPT], "a host cannot build it: only a --device run builds and installs bundled providers; run "
                 "the guide with --device")
HOST_ROWS = {"BC": BC_ROW, "Conscrypt": CONSCRYPT_ROW}


def test_open_leaves_an_empty_list_over_a_stale_file(tmp_path):
    stale = RunTree(tmp_path).log.primitives_missing
    stale.parent.mkdir(parents=True)
    stale.write_text("schemaVersion: 1\nrun: old\nmissing: [{primitive: x}]\n")
    MissingList().open(tmp_path)
    doc = listed(tmp_path)
    assert doc["schemaVersion"] == 1 and doc["run"] != "old" and doc["missing"] == []


def test_a_source_replaces_itself_and_rows_merge_across_sources(tmp_path):
    missing = MissingList()
    missing.open(tmp_path)
    missing.put("sites a", [row()])
    missing.put("sites a", [row()])
    missing.put("sites b", [row(apps=("b",), sites=2, action=STOPPED)])
    [merged] = listed(tmp_path)["missing"]
    assert merged["apps"] == ["a", "b"] and merged["sites"] == 3 and merged["action"] == STOPPED


def test_the_pointer_is_one_event_and_announced_only_with_rows(tmp_path, capsys):
    missing, said = MissingList(), []
    missing.open(tmp_path)
    missing.announce(said.append)
    assert said == []
    missing.put("one", [row()])
    missing.put("two", [row(primitive="Cipher DES")])
    missing.announce(said.append)
    assert said == [pointer_line(RunTree(tmp_path).log.primitives_missing)]


def test_every_unscreened_name_is_reported_with_the_count_and_the_first():
    rows = [type("R", (), {"type": "Cipher", "algorithm": a, "provider": "P", "inputSize": 1, "rowId": a})() for a in ("Z", "B", "B")]
    with pytest.raises(NotScreened) as e:
        build_table(rows, {}, {})
    assert e.value.names == ("Cipher|B|P", "Cipher|Z|P") and e.value.code == "primitive_not_screened"
    assert str(e.value).startswith("primitive_not_screened: ") and "/x/y" in str(NotScreened(e.value.names, "/x/y"))


NAMED_BC = [site("not_on_device", provider="BC", missing="BC"), site("not_on_device", provider="BC", missing="BC")]
BC_FACTS = {"bundled": [{"artifact": "g:bc", "providerName": "BC", "version": "1"}]}
ABSENT = [site("not_on_device", algorithm="X", missing="Cipher X")]
ON_P = [site("explicit", provider="P"), site("default", algorithm="B", provider="P")]


# id, the app's sites and facts, the policy's answer for every code, the device items' names (None: no items file) -> the app's rows
@pytest.mark.parametrize("sites, facts, answer, items, rows", [
    pytest.param(NAMED_BC, BC_FACTS, None, None, [("not_on_device", "Cipher AES", "BC", 2, SKIPPED, ("g:bc:1",))],
                 id="a-not-on-device-site-skips-by-default"),
    pytest.param(NAMED_BC, BC_FACTS, STOP, None, [("not_on_device", "Cipher AES", "BC", 2, STOPPED, ("g:bc:1",))],
                 id="a-not-on-device-site-follows-its-setting"),
    pytest.param(ABSENT, None, None, None, [("absent_on_device", "Cipher X", None, 1, SKIPPED, ())], id="an-absent-site-skips"),
    pytest.param(ABSENT, None, STOP, None, [("absent_on_device", "Cipher X", None, 1, SKIPPED, ())], id="an-absent-site-only-skips"),
    pytest.param(ON_P, None, None, ["Cipher|B|P"], [("no_device_item", "Cipher AES", "P", 1, SKIPPED, ())],
                 id="a-site-on-a-device-provider-no-item-holds"),
])
def test_site_rows(tmp_path, monkeypatch, sites, facts, answer, items, rows):
    app_files(tmp_path, sites, facts)
    if items is not None:
        GroupingTree(tmp_path).items.parent.mkdir(parents=True)
        write_json(GroupingTree(tmp_path).items, {})
        monkeypatch.setattr(missing_rows, "read_items", lambda _: [type("I", (), {"qualified": q})() for q in items])
    if answer:
        policy.install(lambda code: answer)
    try:
        got = site_rows(tmp_path, "a")
    finally:
        policy.reset()
    assert [(r.reason, r.primitive, r.provider, r.sites, r.action, r.coordinates) for r in got] == rows


def test_the_run_log_names_a_site_item_never_measured_unless_a_case_of_it_was(tmp_path):
    app_files(tmp_path, [site("default", provider="P"), site("default", algorithm="B", provider="P")])
    entry = {"stage": "trial", "provider": "P", "type": "Cipher", "occurrences": 1, "rowIds": []}
    write_json(RunTree(tmp_path).run_log, {"schemaVersion": 1, "entries": [
        {**entry, "status": "not_runnable", "algorithm": "AES", "reason": "needs_a_key_in_the_store"},
        {**entry, "status": "skipped", "algorithm": "B", "reason": "one_size"}, {**entry, "status": "measured", "algorithm": "B", "reason": None}]})
    [lost] = measured_rows(tmp_path, "a")
    assert (lost.reason, lost.primitive, lost.action) == ("not_measured", "Cipher AES", SKIPPED)
    assert "needs_a_key_in_the_store" in lost.next


def test_a_scope_measured_only_in_the_other_variant_is_listed(tmp_path, monkeypatch):
    scopes = [{"id": "s1", "engineType": "Cipher", "algorithm": "AES", "provider": "P"}, {"id": "s2", "engineType": "Cipher", "algorithm": "B", "provider": "P"}]
    monkeypatch.setattr(missing_rows.rd, "read_scopes", lambda _: {"scopes": scopes})
    [lost] = variant_rows(tmp_path, "a", [{"scope": "s1", "reason": "variant_not_measured"}, {"scope": "s2", "reason": "no_gain"}])
    assert (lost.reason, lost.primitive, lost.sites) == ("variant_not_measured", "Cipher AES", 1)


def test_not_screened_rows_list_every_name_and_the_apps_using_it(tmp_path):
    app_files(tmp_path, [site("default", provider="P")])
    used, unused = not_screened_rows(tmp_path, ("Cipher|AES|P", "Cipher|Z|Q"), ["a"])
    assert (used.apps, used.sites, used.action, used.reason) == (("a",), 1, STOPPED, "not_screened")
    assert (unused.apps, unused.sites) == ((), 0) and unused.next == CODES["primitive_not_screened"].next


def _found(*kinds):
    coordinate = Coordinate("g:p", (("a", "1"),))
    matched = Suggestion("P", "g:p", "1", ("a",), entry={"artifact": "g:p:1", "create": "X"}, applied=False)
    return Suggestions((MissingProvider("P", ("a",), (coordinate,), 2),), matched=(matched,) if "matched" in kinds else ())


NEXT = {HOST_CANNOT_BUILD: CONSCRYPT_ROW[2], BUNDLED_MISSING: ADD_PROVIDERS}


@pytest.mark.parametrize("policy_, on_device, configured, kinds, reason", [
    (BundledPolicy(APPLY), False, frozenset(), ("matched",), HOST_CANNOT_BUILD),
    (BundledPolicy(), False, frozenset({"g:p"}), (), HOST_CANNOT_BUILD),
    (BundledPolicy("suggest"), False, frozenset(), ("matched",), BUNDLED_MISSING),
    (BundledPolicy(APPLY), True, frozenset(), (), BUNDLED_MISSING)],
    ids=["host-apply-matched", "host-configured", "host-suggest", "device-apply"])
def test_a_provider_row_says_when_the_host_cannot_build_it(policy_, on_device, configured, kinds, reason):
    [r] = bundled_rows(_found(*kinds), policy_, on_device, configured)
    assert (r.reason, r.provider, r.primitive, r.sites, r.coordinates, r.next) == (reason, "P", None, 2, ("g:p:1",), NEXT[reason])


def _pointers(flow_):
    return [e for e in read_events(RunTree(flow_.device).log.events) if e.data.get("pointer")]


def apply_from_apps(flow):
    flow.bundled = {"fromApps": "apply"}


def configured_conscrypt(flow):
    flow.global_yaml.write_text(flow.global_yaml.read_text().replace("bundled: []", f"bundled: [{{artifact: '{CONSCRYPT}', create: a.X}}]"))


def provider_rows(device):
    return {r["provider"]: (r["reason"], r["coordinates"], r["next"]) for r in listed(device)["missing"] if r["primitive"] is None}


# id, the host's bundled setting -> the bundled config written, the provider rows (reason, coordinates, next), the pipeline runs
@pytest.mark.parametrize("setup, outcome", [
    # one probe, one benchmark: the rerun only a device's probe can answer is gone
    pytest.param(apply_from_apps, (False, HOST_ROWS, 2), id="host-apply-applies-nothing-and-lists-the-row"),
    pytest.param(configured_conscrypt, (False, HOST_ROWS, 2), id="host-with-a-configured-provider-does-not-probe-again"),
])
def test_host_bundled(scoped, setup, outcome):
    setup(scoped)
    flow_targets(scoped, target(scoped, "tls", SHA, ships=CONSCRYPT))
    assert (RunTree(scoped.device).bundled_config.exists(), provider_rows(scoped.device), scoped.device_runs()) == outcome


def _guide_out(flow_, capsys, root):
    """The guide's whole stdout, which flow_targets filters."""
    path = flow_.settings()
    document = yaml.safe_load(path.read_text())
    document["apps"] = {"targets": [str(root)], "perfMode": ["latency", "throughput"]}
    path.write_text(yaml.safe_dump(document))
    guide(["--agent", "dry-run", "--perfrepair-config", str(path), *flow_.where()])
    return capsys.readouterr().out.splitlines()


def test_the_pointer_is_the_last_line_when_the_guide_stops(scoped, capsys):
    scoped.stops = {"bundled_missing": "stop"}
    _guide_out(scoped, capsys, scoped.sha)
    assert len(_pointers(scoped)) == 1
    assert [r["action"] for r in listed(scoped.device)["missing"] if r["provider"] == "BC" and r["primitive"] is None] == [STOPPED]


def test_a_clean_rerun_keeps_only_the_benchmarks_coded_gap(scoped, capsys):
    _guide_out(scoped, capsys, scoped.sha)
    assert listed(scoped.device)["missing"] != []
    # with the filter off no bundled step runs and this app's site resolves; the gate checks the whole plan, whose
    # lost case the fixture's delta already retried
    scoped.filter = False
    _guide_out(scoped, capsys, scoped.sha)
    assert [(r["reason"], r["action"]) for r in listed(scoped.device)["missing"]] == [("not_benchmarked", "skipped")]


def test_not_screened_stops_with_every_name_listed_and_next_naming_the_file(scoped, capsys, monkeypatch):
    from perfrepair.device import primitives
    scoped.bundled = {}
    monkeypatch.setattr(primitives, "status_of", lambda _: {})
    flow_targets(scoped, scoped.sha)
    path = RunTree(scoped.device).log.primitives_missing
    failed = json.dumps([e for e in scoped.events() if e["data"].get("code") == "prerequisites_failed"])
    assert "primitive_not_screened" in failed and str(path) in failed
    rows = [r for r in listed(scoped.device)["missing"] if r["reason"] == "not_screened"]
    assert len(rows) > 1 and {r["action"] for r in rows} == {STOPPED}
