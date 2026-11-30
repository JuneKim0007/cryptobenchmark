"""A derived config's sources and the delta's layer check: a layer edited since the run is refused, a copy perf-repair
rewrote is checked through the sources recorded for the copy the benchmark read."""
import pytest
import yaml
from testkit.flows.perf_repair.recorded import ran_with
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.settings.authored import Authored
from perfrepair.device import derived
from perfrepair.device.delta_config import write_delta_config, write_rerun_config
from testkit.flows.perf_repair.names import GCM_SLOW

BASE = "schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {processRepetitions: 3}\n"


def _effective(tmp_path, *layers):
    path = tmp_path / "effective.yaml"
    path.write_text(yaml.safe_dump({"generatedFrom": {"layers": [{"path": p.name, "sha256": file_digest(p)} for p in layers]}}))
    return path


def _copy(tmp_path, base, selection):
    return derived.generated(tmp_path / "used-global.yaml", base, "device.filterByApps", {**yaml.safe_load(base.read_text()), "selection": selection})


def _own(tmp_path, base):
    return base, _effective(tmp_path, base), None


def _own_edited(tmp_path, base):
    effective = _effective(tmp_path, base)
    base.write_text(BASE.replace("3", "5"))
    return base, effective, rf"delta_unconfigured: {base}: layer {base} changed since the run$"


def _copy_of_unchanged(tmp_path, base):
    copy = _copy(tmp_path, base, {"testSet": "a.yaml"})
    effective = _effective(tmp_path, copy)
    _copy(tmp_path, base, {"testSet": "b.yaml"})
    return copy, effective, None


def _copy_of_edited(tmp_path, base):
    copy, effective, _ = _copy_of_unchanged(tmp_path, base)
    base.write_text(BASE.replace("3", "5"))
    _copy(tmp_path, base, {"testSet": "b.yaml"})
    return copy, effective, rf"delta_unconfigured: .*layer {base} changed since the run$"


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
    _own, _own_edited, _copy_of_unchanged, _copy_of_edited, _hand_edited, _gone, _no_layers,
    lambda _tmp_path, base: (base, None, "delta_unconfigured: .*the stored run's manifest names no effective.yaml"), _other_record,
], ids=["own-source-unchanged-passes", "own-source-edited-after-the-run", "copy-of-an-unchanged-base-passes", "copy-of-an-edited-base",
        "copy-edited-by-hand-is-checked-by-its-bytes", "layer-gone", "effective-without-layers", "no-effective", "record-of-another-version"])
def test_unchanged(tmp_path, made):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    stored, effective, why = made(tmp_path, base)
    if why is None:
        derived.unchanged(stored, effective)
    else:
        with pytest.raises(InputError, match=f"^{why}"):
            derived.unchanged(stored, effective)


def copy_record(tmp_path, base, _patch):
    copy, effective, _ = _copy_of_unchanged(tmp_path, base)
    recorded = yaml.safe_load(effective.read_text())["generatedFrom"]["layers"][0]["sha256"]
    return set(yaml.safe_load(derived.record_of(copy).read_text())["copies"]) == {recorded, file_digest(copy)}


def copy_of_copy(tmp_path, base, _patch):
    first = derived.generated(tmp_path / "metrics-global.yaml", base, "perfMode owns run.metrics", yaml.safe_load(BASE))
    second = _copy(tmp_path, first, {"testSet": "a.yaml"})
    return derived.sources(second) == derived.sources(first) == derived.sources(base)


def composition(tmp_path, _base, patch):
    base = tmp_path / "groups/g.yaml"
    base.parent.mkdir()
    base.write_text("layers: [../base.yaml]\n")
    layers = ({"path": "../base.yaml", "sha256": "a" * 64}, {"path": "g.yaml", "sha256": "b" * 64})
    patch.setattr(derived.authored, "read", lambda path: Authored(base, yaml.safe_load(BASE), {}, layers))
    return derived.sources(base) == [{"path": str(tmp_path / "groups/../base.yaml"), "sha256": "a" * 64}, {"path": str(base), "sha256": "b" * 64}]


def removed(tmp_path, base, _patch):
    copy = _copy(tmp_path, base, {})
    derived.removed(copy)
    return (copy.exists(), derived.record_of(copy).exists())


@pytest.mark.parametrize("read, value", [
    (lambda t, base, _p: derived.sources(base) == [{"path": str(base), "sha256": file_digest(base)}], True),
    (copy_record, True), (copy_of_copy, True), (composition, True), (removed, (False, False)),
], ids=["a-file-without-layers-is-its-own-source", "a-copy-records-every-copy-the-run-read", "a-copy-of-a-copy-records-the-authored-sources",
        "a-composition-base-records-its-layers-absolute", "a-removed-copy-takes-its-record"])
def test_sources(tmp_path, monkeypatch, read, value):
    base = tmp_path / "global.yaml"
    base.write_text(BASE)
    assert read(tmp_path, base, monkeypatch) == value


def test_a_delta_and_a_rerun_refuse_a_config_edited_since_the_run(device, tmp_path):
    config = tmp_path / "global.yaml"
    config.write_text(config.read_text() + "run: {processRepetitions: 2}\n")
    for write in (lambda: write_delta_config(config, device, {GCM_SLOW}), lambda: write_rerun_config(config, device, {GCM_SLOW})):
        with pytest.raises(InputError, match=rf"^delta_unconfigured: {config}: layer {config} changed since the run$"):
            write()
    ran_with(device, config)
    written = write_rerun_config(config, device, {GCM_SLOW})
    assert derived.sources(written) == derived.sources(config)
