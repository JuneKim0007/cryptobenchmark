"""The parse-only check through the real CheckConfigKt."""
import pytest

from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.settings import config_check


@pytest.mark.gradle
def test_the_real_parser_catches_a_typo_and_a_bad_provider_before_any_build(tmp_path):
    good = tmp_path / "global.yaml"
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    good.write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {orderSeed: 1}\nproviders: {bundled: [{artifact: 'a:b:1', create: org.example.C}]}\n")
    [one] = config_check.parse_all([good])
    assert one["testSet"].endswith("set.yaml") and one["bundled"] == [{"artifact": "a:b:1", "create": "org.example.C"}]
    good.write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\n")
    with pytest.raises(config_check.ConfigCheckError, match="missing_field: global.yaml: run.orderSeed"):
        config_check.parse_all([good])
    good.write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {orderSeed: 1}\nrnu: {seed: 1}\n")
    with pytest.raises(config_check.ConfigCheckError, match="^unknown_section: global.yaml: ") as refused:
        config_check.parse_all([good])
    assert refused.value.code == "unknown_section"
    good.write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {orderSeed: 1}\n")
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\ninclde: []\n")
    with pytest.raises(config_check.ConfigCheckError, match=r"^unknown_keys: set.yaml: testSet \[inclde\]") as refused:
        config_check.parse_all([good])
    assert refused.value.code == "unknown_keys"
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    good.write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {orderSeed: 1}\nproviders: {bundled: [{artifact: 'a:b:1', create: C}]}\n")
    with pytest.raises(config_check.ConfigCheckError, match="invalid_create"):
        config_check.parse_all([good])


@pytest.mark.gradle
def test_a_composition_is_resolved_by_the_real_parser_and_a_flat_file_as_python_reads_it(tmp_path):
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / "base.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {orderSeed: 1, passes: {timing: {samples: 5}, energy: {samples: 9}}}\n")
    (tmp_path / "energy.yaml").write_text("run: {passes: {energy: {samples: 2}}, passOrder: [energy]}\n")
    (tmp_path / "c.yaml").write_text("schemaVersion: 1\nlayers: [base.yaml, energy.yaml]\n")
    [composed, flat] = config_check.parse_all([tmp_path / "c.yaml", tmp_path / "base.yaml"])
    assert composed["resolved"] == {"schemaVersion": 1, "selection": {"testSet": "set.yaml"},
                                    "run": {"orderSeed": 1, "passes": {"timing": {"samples": 5}, "energy": {"samples": 2}}, "passOrder": ["energy"]}}
    assert [s["path"] for s in composed["sources"]] == ["base.yaml", "energy.yaml", "c.yaml"]
    assert flat["resolved"] == read_yaml(tmp_path / "base.yaml")
