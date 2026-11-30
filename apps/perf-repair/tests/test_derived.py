"""A derived config's sources and the delta's layer check: a layer edited since the run is refused, a copy perf-repair
rewrote is checked through the sources recorded for the copy the benchmark read."""
import pytest
import yaml
from helpers import ran_with
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.settings.authored import Authored
from perfrepair.device import derived
from perfrepair.device.delta_config import write_delta_config, write_rerun_config
from test_benchmark_gate import GCM_SLOW, device  # noqa: F401

BASE = "schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {processRepetitions: 3}\n"


def _effective(tmp_path, *layers):
    path = tmp_path / "effective.yaml"
    path.write_text(yaml.safe_dump({"generatedFrom": {"layers": [{"path": p.name, "sha256": file_digest(p)} for p in layers]}}))
    return path


def _copy(tmp_path, base, selection):
    return derived.generated(tmp_path / "used-global.yaml", base, "device.filterByApps", {**yaml.safe_load(base.read_text()), "selection": selection})


def test_a_file_without_layers_is_its_own_source_and_an_edit_after_the_run_is_refused(tmp_path):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    effective = _effective(tmp_path, base)
    assert derived.sources(base) == [{"path": str(base), "sha256": file_digest(base)}]
    derived.unchanged(base, effective)
    base.write_text(BASE.replace("3", "5"))
    with pytest.raises(InputError, match=rf"^delta_unconfigured: {base}: layer {base} changed since the run$"):
        derived.unchanged(base, effective)


def test_a_copy_rewritten_from_an_unchanged_base_passes_and_an_edited_base_is_refused(tmp_path):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    copy = _copy(tmp_path, base, {"testSet": "a.yaml"})
    effective = _effective(tmp_path, copy)
    _copy(tmp_path, base, {"testSet": "b.yaml"})
    assert set(yaml.safe_load(derived.record_of(copy).read_text())["copies"]) == {
        yaml.safe_load(effective.read_text())["generatedFrom"]["layers"][0]["sha256"], file_digest(copy)}
    derived.unchanged(copy, effective)
    base.write_text(BASE.replace("3", "5"))
    _copy(tmp_path, base, {"testSet": "b.yaml"})
    with pytest.raises(InputError, match=rf"layer {base} changed since the run$"):
        derived.unchanged(copy, effective)


def test_a_copy_of_a_copy_records_the_authored_sources(tmp_path):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    first = derived.generated(tmp_path / "metrics-global.yaml", base, "perfMode owns run.metrics", yaml.safe_load(BASE))
    second = _copy(tmp_path, first, {"testSet": "a.yaml"})
    assert derived.sources(second) == derived.sources(first) == derived.sources(base)


def test_a_composition_base_records_its_layers_absolute(tmp_path, monkeypatch):
    base = tmp_path / "groups/g.yaml"
    base.parent.mkdir()
    base.write_text("layers: [../base.yaml]\n")
    layers = ({"path": "../base.yaml", "sha256": "a" * 64}, {"path": "g.yaml", "sha256": "b" * 64})
    monkeypatch.setattr(derived.authored, "read", lambda path: Authored(base, yaml.safe_load(BASE), {}, layers))
    assert derived.sources(base) == [{"path": str(tmp_path / "groups/../base.yaml"), "sha256": "a" * 64},
                                     {"path": str(base), "sha256": "b" * 64}]


def _hand_edited(tmp_path, base):
    copy = _copy(tmp_path, base, {"testSet": "a.yaml"})
    effective = _effective(tmp_path, copy)
    copy.write_text(copy.read_text() + "analysis: {}\n")
    return copy, effective, f"delta_unconfigured: .*layer {copy} changed since the run"


def _gone(tmp_path, base):
    layer = tmp_path / "layer.yaml"
    layer.write_text(BASE)
    effective = _effective(tmp_path, layer)
    layer.unlink()
    return layer, effective, f"delta_unconfigured: .*layer {layer} is gone since the run"


def _no_layers(tmp_path, base):
    (tmp_path / "effective.yaml").write_text("generatedFrom: {global: global.yaml}\n")
    return base, tmp_path / "effective.yaml", "delta_unconfigured: .*records no generatedFrom.layers"


def _other_record(tmp_path, base):
    copy = _copy(tmp_path, base, {"testSet": "a.yaml"})
    record = derived.record_of(copy)
    record.write_text(record.read_text().replace("schemaVersion: 1", "schemaVersion: 2"))
    return copy, _effective(tmp_path, copy), "unsupported_schema_version: used-global.sources.yaml: 2, this build reads 1"


@pytest.mark.parametrize("made", [
    _hand_edited, _gone, _no_layers,
    lambda _tmp_path, base: (base, None, "delta_unconfigured: .*the stored run's manifest names no effective.yaml"), _other_record,
], ids=["copy-edited-by-hand-is-checked-by-its-bytes", "layer-gone", "effective-without-layers", "no-effective", "record-of-another-version"])
def test_a_delta_refuses(tmp_path, made):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    stored, effective, why = made(tmp_path, base)
    with pytest.raises(InputError, match=f"^{why}"):
        derived.unchanged(stored, effective)


def test_a_removed_copy_takes_its_record(tmp_path):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    copy = _copy(tmp_path, base, {})
    derived.removed(copy)
    assert not copy.exists() and not derived.record_of(copy).exists()


def test_a_delta_and_a_rerun_refuse_a_config_edited_since_the_run(device, tmp_path):  # noqa: F811
    config = tmp_path / "global.yaml"
    config.write_text(config.read_text() + "run: {processRepetitions: 2}\n")
    for write in (lambda: write_delta_config(config, device, {GCM_SLOW}), lambda: write_rerun_config(config, device, {GCM_SLOW})):
        with pytest.raises(InputError, match=rf"^delta_unconfigured: {config}: layer {config} changed since the run$"):
            write()
    ran_with(device, config)
    written = write_rerun_config(config, device, {GCM_SLOW})
    assert derived.sources(written) == derived.sources(config)
