"""device.bundled: the missing set, one table of catalog suggestions, the suggestions validator, version order and the applied config."""
import json

import pytest

import yaml

from perfrepair.dto.site import SITES_SCHEMA_VERSION
from perfrepair.catalog.bundled_providers import BundledCatalog, BundledRow
from perfrepair.device.bundled_config import bundled_config, configured, harness_config
from perfrepair.device.bundled_missing import missing_set
from perfrepair.device.bundled_suggest import suggest
from perfrepair.dto.bundled import OFF, BundledPolicy, Coordinate, MissingProvider, entries_digest
from cryptobench.shared.versions.order import newest
from cryptobench.shared.settings.bundled import BundledError
from perfrepair.inputs.check import check_from_apps
from perfrepair.validation.bundled import validate_suggestions

CATALOG = BundledCatalog({
    "g:aaa": BundledRow("g:aaa", "Aaa", "g.Aaa#make", "S", alias="BundledAaa", notes="seen once"),
    "g:aaa-old": BundledRow("g:aaa-old", "Aaa", "g.Aaa#make", "S", alias="BundledAaa"),
    "g:bbb": BundledRow("g:bbb", "Bbb", "g.Bbb", "S", blocked="harness duplicate_name"),
})


def app(device, name, bundled=(), sites=()):
    folder = device / name
    folder.mkdir(parents=True)
    (folder / "app.json").write_text(json.dumps({"bundled": [
        {"artifact": a, "providerName": p, "version": v} for a, p, v in bundled]}))
    (folder / "sites.json").write_text(json.dumps({"schemaVersion": SITES_SCHEMA_VERSION, "sites": [
        {"resolution": r, "resolvedProvider": p} for r, p in sites]}))


def test_the_missing_set_is_what_neither_the_device_nor_the_config_holds(tmp_path):
    app(tmp_path, "one", [("g:aaa", "Aaa", "1.2"), ("g:plat", "Plat", "3"), ("g:conf", "Conf", "1"), ("g:lib", None, "1")])
    app(tmp_path, "two", [("g:aaa", "Aaa", "1.10")], [("not_on_device", "Ccc"), ("not_on_device", "Ccc"), ("default", "X")])
    found = missing_set(tmp_path, ["one", "two", "absent"], frozenset({"Plat"}), frozenset({"g:conf"}))
    assert found == [MissingProvider("Aaa", ("one", "two"), (Coordinate("g:aaa", (("one", "1.2"), ("two", "1.10"))),)),
                     MissingProvider("Ccc", ("two",), (), 2)]
    assert found[0].coordinates[0].version == "1.10"


def coordinates(provider, artifact, *pins):
    return MissingProvider(provider, tuple(a for a, _ in pins), (Coordinate(artifact, tuple(pins)),))


def found_rows(found):
    return {"matched": [(s.artifact, s.version, s.entry, s.notes) for s in found.matched],
            "blocked": [(s.provider, s.reason) for s in found.blocked], "unmatched": [(s.provider, s.reason, s.entry) for s in found.unmatched],
            "left": [m.provider for m in found.left()], "applied": [s.artifact for s in found.applied]}


PINNED = BundledCatalog({"g:p": BundledRow("g:p", "P", "C", "S", alias="BundledP", badVersions=("2.0",))})
AAA_1 = {"artifact": "g:aaa:1", "create": "g.Aaa#make", "alias": "BundledAaa"}

# id, the missing set, the catalog, apply -> what suggest matched, blocked, left unmatched and applied
SUGGESTED = [
    ("matches-blocks-and-never-guesses", [
        MissingProvider("Aaa", ("a",), (Coordinate("g:aaa", (("a", "1.0"),)), Coordinate("g:aaa-old", (("a", "0.9"),)))),
        coordinates("Bbb", "g:bbb", ("b", "2")), MissingProvider("Ccc", ("c",), ()), coordinates("Ddd", "g:ddd", ("d", "1")),
        coordinates("Eee", "g:aaa", ("e", None))], CATALOG, True,
     {"matched": [("g:aaa", "1.0", {**AAA_1, "artifact": "g:aaa:1.0"}, "seen once")], "blocked": [("Bbb", "harness duplicate_name")],
      "unmatched": [("Aaa", "name_taken", None), ("Ccc", "no_coordinates", None), ("Ddd", "no_catalog_row", None),
                    ("Eee", "no_catalog_row", None)], "left": ["Bbb", "Ccc", "Ddd", "Eee"], "applied": ["g:aaa"]}),
    ("a-matched-row-without-a-pinned-version-is-unmatched", [coordinates("Aaa", "g:aaa", ("a", "$v"))], CATALOG, True,
     {"matched": [], "blocked": [], "unmatched": [("Aaa", "no_pinned_version", None)], "left": ["Aaa"], "applied": []}),
    ("without-apply-applies-nothing", [coordinates("Aaa", "g:aaa", ("a", "1"))], CATALOG, False,
     {"matched": [("g:aaa", "1", AAA_1, "seen once")], "blocked": [], "unmatched": [], "left": ["Aaa"], "applied": []}),
    ("a-known-bad-pin-is-never-built-when-another-pin-exists", [coordinates("P", "g:p", ("a", "1.0"), ("b", "2.0"))], PINNED, True,
     {"matched": [("g:p", "1.0", {"artifact": "g:p:1.0", "create": "C", "alias": "BundledP"}, None)], "blocked": [], "unmatched": [],
      "left": [], "applied": ["g:p"]}),
    ("every-pin-bad-is-blocked", [coordinates("P", "g:p", ("b", "2.0"))], PINNED, True,
     {"matched": [], "blocked": [("P", "every pin is a known bad version: 2.0")], "unmatched": [], "left": ["P"], "applied": []}),
]


@pytest.mark.parametrize("missing, catalog, apply, found", [pytest.param(*row[1:], id=row[0]) for row in SUGGESTED])
def test_suggest(missing, catalog, apply, found):
    made = suggest(missing, catalog, apply=apply)
    assert (found_rows(made), validate_suggestions(made.to_json("apply" if apply else "suggest", "c.yaml"))) == (found, [])


def good():
    found = suggest([MissingProvider("Aaa", ("a",), (Coordinate("g:aaa", (("a", "1"),)),)),
                     MissingProvider("Bbb", ("b",), (Coordinate("g:bbb", (("b", "2"),)),))], CATALOG, apply=True)
    return found.to_json("apply", "c.yaml")


@pytest.mark.parametrize("change, problem", [
    (lambda d: d.update(fromApps="off"), "fromApps 'off' writes no suggestions"),
    (lambda d: d["counts"].update(applied=0), "counts.applied 0, the file lists 1"),
    (lambda d: d["blocked"][0].update(applied=True), "blocked[0]: applied on a blocked row"),
    (lambda d: d["blocked"][0].pop("reason"), "blocked[0]: no reason"),
    (lambda d: d["matched"][0]["entry"].update(artifact="g:aaa:9"), "matched[0]: entry artifact 'g:aaa:9' is not g:aaa:1"),
    (lambda d: d.update(fromApps="suggest"), "matched[0]: applied with fromApps suggest"),
    (lambda d: d["matched"][0].update(apps=[]), "matched[0]: apps is not a non-empty list of app ids"),
])
def test_each_bad_suggestions_file_names_its_problem_first(change, problem):
    doc = good()
    change(doc)
    assert validate_suggestions(doc)[0] == problem


# pins today's order, not Gradle's, for a qualifier: 1-C fixes it and changes those two rows
@pytest.mark.parametrize("versions, wanted", [
    pytest.param(["1.9", "1.10", "1.+", None, "$v"], "1.10", id="gradle-order-over-pinned-versions-only"),
    pytest.param([None], None, id="no-pinned-version"),
    pytest.param(["2.5.2", "2.5.2-rc1"], "2.5.2-rc1", id="today-a-qualifier-ranks-above-its-release"),
    pytest.param(["1.1.a", "1.1.1"], "1.1.a", id="today-a-letter-ranks-above-a-number"),
])
def test_newest(versions, wanted):
    assert newest(versions) == wanted


def test_the_entries_digest_is_stable_and_none_when_empty():
    assert (entries_digest([]), entries_digest([{"a": 1}])) == (None, entries_digest([{"a": 1}]))


def test_a_bare_off_in_yaml_is_off_with_no_warning():
    value = yaml.safe_load("fromApps: off")["fromApps"]
    check_from_apps("device.bundled.fromApps", value)
    assert BundledPolicy.read(value).fromApps == OFF


def applied_folder(tmp_path):
    device, base = tmp_path / "device", tmp_path / "global.yaml"
    device.mkdir()
    base.write_text("selection: {testSet: t.yaml}\nproviders: {bundled: [{artifact: 'g:own:1', create: g.Own}]}\n")
    return device, base


@pytest.mark.parametrize(("entry", "code"), [("g:own:1", "wrong_type"), ({"create": "g.X"}, "missing_field"),
                                             ({"artifact": "g:a:1"}, "missing_field"), ({"artifact": 7, "create": "g.X"}, "wrong_type"),
                                             ({"artifact": "g:a:1", "create": "g.X", "other": 1}, "unknown_keys"),
                                             ({"artifact": "", "create": "g.X"}, "invalid_artifact")])
def test_a_providers_bundled_entry_kotlin_refuses_is_refused_never_dropped(tmp_path, entry, code):
    base = tmp_path / "global.yaml"
    base.write_text(yaml.safe_dump({"providers": {"bundled": [{"artifact": "g:own:1", "create": "g.Own"}, entry]}}))
    with pytest.raises(BundledError, match=rf"^{code}: {base}: "):
        configured(base)


def test_applied_entries_append_to_the_base_and_none_use_it_as_it_is(tmp_path):
    device, base = applied_folder(tmp_path)
    made = bundled_config(base, device, [{"artifact": "g:aaa:1", "create": "g.Aaa"}])
    document = yaml.safe_load(made.read_text())
    assert [e["artifact"] for e in document["providers"]["bundled"]] == ["g:own:1", "g:aaa:1"]
    assert document["selection"]["testSet"] == str(tmp_path / "t.yaml")
    assert bundled_config(base, device, []) == base and not made.exists()


def test_the_harness_builds_what_the_device_stage_applied(tmp_path):
    device, base = applied_folder(tmp_path)
    assert harness_config(device, None, tmp_path) is None and harness_config(device, base, tmp_path) == base
    made = bundled_config(base, device, [{"artifact": "g:aaa:1", "create": "g.Aaa"}])
    entry = {"artifact": "g:aaa:1", "create": "g.Aaa"}
    (device / "bundled-suggestions.yaml").write_text(yaml.safe_dump({"matched": [{"applied": True, "entry": entry}]}))
    assert harness_config(device, None, tmp_path) == made
    app_folder = tmp_path / "app"
    lighter = yaml.safe_load(harness_config(device, base, app_folder).read_text())
    assert [e["artifact"] for e in lighter["providers"]["bundled"]] == ["g:own:1", "g:aaa:1"]
