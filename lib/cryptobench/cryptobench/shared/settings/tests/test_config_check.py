"""The parse-only check: CheckConfigKt's output read back per file (a composition's resolved document and layer sources), its first refusal
one ConfigCheckError by its code; one gradle row runs the real CheckConfigKt."""
import pytest
import yaml

from cryptobench.shared.device import gradle_runner
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.settings import config_check
from testkit.fakes.gradle import fake_gradle

RESOLVED = {"schemaVersion": 1, "selection": {"testSet": "set.yaml"},
            "run": {"orderSeed": 1, "passes": {"timing": {"samples": 5}, "energy": {"samples": 2}}, "passOrder": ["energy"]}}
COMPOSED = {"global": "c.yaml", "testSet": "set.yaml", "bundled": [], "resolved": RESOLVED, "sources": [{"path": "base.yaml", "sha256": "a"}]}


def failed(message):
    def answer(_arguments):
        raise gradle_runner.ToolFailed(message)
    return answer


# id, CheckConfigKt's answer, the files read back or the refusal's code
ROWS = [
    ("one-per-file", lambda _a: yaml.safe_dump([COMPOSED, {"global": "g.yaml", "resolved": {}}]).splitlines(), [COMPOSED, {"global": "g.yaml", "resolved": {}}]),
    ("unknown-keys", failed("unknown_keys: set.yaml: testSet [inclde]"), "unknown_keys"),
    ("unknown-section", failed("unknown_section: global.yaml: [rnu]"), "unknown_section"),
    ("missing-field", failed("missing_field: global.yaml: run.orderSeed"), "missing_field"),
]


@pytest.mark.parametrize("answer, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_parse_all(tmp_path, monkeypatch, answer, expected):
    calls = fake_gradle(monkeypatch, CheckConfigKt=answer)
    if isinstance(expected, str):
        with pytest.raises(config_check.ConfigCheckError) as refused:
            config_check.parse_all([tmp_path / "c.yaml", tmp_path / "g.yaml"])
        assert refused.value.code == expected
    else:
        assert config_check.parse_all([tmp_path / "c.yaml", tmp_path / "g.yaml"]) == expected
    assert calls == [("CheckConfigKt", f"{tmp_path / 'c.yaml'} {tmp_path / 'g.yaml'}")]


@pytest.mark.gradle
def test_the_real_parser_resolves_a_composition_reads_a_flat_file_and_refuses_a_typo(tmp_path):
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / "base.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrun: {orderSeed: 1, passes: {timing: {samples: 5}, energy: {samples: 9}}}\n")
    (tmp_path / "energy.yaml").write_text("run: {passes: {energy: {samples: 2}}, passOrder: [energy]}\n")
    (tmp_path / "c.yaml").write_text("schemaVersion: 1\nlayers: [base.yaml, energy.yaml]\n")
    [composed, flat] = config_check.parse_all([tmp_path / "c.yaml", tmp_path / "base.yaml"])
    assert composed["resolved"] == RESOLVED and [s["path"] for s in composed["sources"]] == ["base.yaml", "energy.yaml", "c.yaml"]
    assert flat["resolved"] == read_yaml(tmp_path / "base.yaml")
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\ninclde: []\n")
    with pytest.raises(config_check.ConfigCheckError, match=r"^unknown_keys: set.yaml: testSet \[inclde\]") as refused:
        config_check.parse_all([tmp_path / "base.yaml"])
    assert refused.value.code == "unknown_keys"
