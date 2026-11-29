import json
from pathlib import Path

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.settings import authored, bundled, config_check

# the cases Kotlin's BesideAuthoredParityTest reads too
BESIDE = json.loads((paths.repo().contract_documents / "beside-authored.json").read_text())
# the cases Kotlin's BundledCasesParityTest reads too
BUNDLED = json.loads((paths.repo().contract_documents / "bundled-cases.json").read_text())


def read(tmp_path, text):
    (tmp_path / "global.yaml").write_text(text)
    return authored.read(tmp_path / "global.yaml")


def test_the_named_files_are_against_the_global_file(tmp_path):
    given = read(tmp_path, "selection: {testSet: sets/a.yaml, knownVectors: ~/mine.yaml}\n")
    assert given.test_set == tmp_path / "sets/a.yaml"
    assert given.known_vectors == Path.home() / "mine.yaml"


@pytest.mark.parametrize("case", BESIDE["cases"], ids=lambda case: case["value"])
def test_the_test_set_path_is_kotlins_beside_authored(case):
    # location parity: pathlib drops a "." part that java.io.File keeps
    assert paths.beside(BESIDE["settingsFile"], case["value"]) == Path(case["path"])
    given = authored.Authored(Path(BESIDE["settingsFile"]), {"selection": {"testSet": case["value"]}})
    assert given.test_set == Path(case["path"])


def test_nothing_named_is_none_and_no_bundled(tmp_path):
    given = read(tmp_path, "schemaVersion: 1\n")
    assert (given.test_set, given.known_vectors, given.bundled) == (None, None, [])


def test_a_bad_bundled_list_is_refused_only_where_it_is_read(tmp_path):
    given = read(tmp_path, "schemaVersion: 1\nselection: {testSet: a.yaml}\nproviders: {bundled: [{create: a.B}]}\n")
    assert given.test_set == tmp_path / "a.yaml"
    with pytest.raises(bundled.BundledError, match=f"^missing_field: {tmp_path / 'global.yaml'}: artifact at providers.bundled\\[0\\]$"):
        given.bundled


@pytest.mark.parametrize("case", BUNDLED["cases"], ids=lambda case: case["name"])
def test_each_bundled_case_has_kotlins_code(case):
    try:
        bundled.entries({"providers": case["providers"]}, "global.yaml")
        code = None
    except bundled.BundledError as refused:
        code = refused.code
    assert code == case["code"]


def test_a_missing_global_file_is_missing_file(tmp_path):
    with pytest.raises(InputError, match=r"^missing_file: "):
        authored.read(tmp_path / "absent.yaml")


def resolved_by_kotlin(monkeypatch, resolved, sources):
    calls = []
    def output_of(arguments, main_class):
        calls.append((arguments, main_class))
        return yaml.safe_dump([{"global": arguments, "testSet": "t.yaml", "bundled": [], "resolved": resolved, "sources": sources}]).splitlines()
    config_check._parsed.cache_clear()
    monkeypatch.setattr(config_check.gradle_runner, "output_of", output_of)
    return calls


def test_a_composition_reads_the_document_checkconfigkt_resolved_once_per_file(tmp_path, monkeypatch):
    resolved = {"schemaVersion": 1, "selection": {"testSet": "sets/a.yaml"}, "run": {"orderSeed": 1, "passes": {"energy": {"samples": 2}}}}
    sources = [{"path": "base.yaml", "sha256": "a"}, {"path": "energy.yaml", "sha256": "b"}]
    calls = resolved_by_kotlin(monkeypatch, resolved, sources)
    (tmp_path / "sub").mkdir()
    given = read(tmp_path, "schemaVersion: 1\nlayers: [base.yaml, overlay.yaml]\n")
    assert (given.document, given.own, given.layers) == (resolved, {"schemaVersion": 1, "layers": ["base.yaml", "overlay.yaml"]}, tuple(sources))
    assert given.test_set == tmp_path / "sets/a.yaml"
    authored.read(tmp_path / "sub/../global.yaml")
    assert [main for _, main in calls] == ["CheckConfigKt"]


def test_a_file_without_layers_starts_no_jvm(tmp_path, monkeypatch):
    calls = resolved_by_kotlin(monkeypatch, {}, [])
    given = read(tmp_path, "schemaVersion: 1\nrun: {orderSeed: 1}\n")
    assert (given.document, given.own, given.layers, calls) == ({"schemaVersion": 1, "run": {"orderSeed": 1}},) * 2 + ((), [])
