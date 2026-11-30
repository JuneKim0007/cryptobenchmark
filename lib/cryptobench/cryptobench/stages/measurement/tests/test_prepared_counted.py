"""prepared_counted: one line from prepared.yaml and skipped.yaml, the variants and the skips by code."""
import pytest
import yaml

from cryptobench.stages.measurement import benchmark


@pytest.mark.parametrize("prepared, skips, line", [
    ([{"id": "a", "variant": "fixed"}, {"id": "b", "variant": "notFixed"}, {"id": "c", "variant": "fixed"}],
     [{"caseId": "d", "code": "keystore_unsupported"}, {"caseId": "e", "code": "keystore_unsupported"}],
     "prepared_counted: 3 cases (fixed: 2, notFixed: 1), 2 skipped (keystore_unsupported: 2); see skipped.yaml"),
    ([{"id": "a"}], [], "prepared_counted: 1 cases, 0 skipped"),
    (None, None, "prepared_counted: 0 cases, 0 skipped"),
], ids=["variants-and-skips", "no-variant", "nothing-prepared"])
def test_the_prepared_line(tmp_path, capsys, prepared, skips, line):
    if prepared is not None:
        (tmp_path / "prepared.yaml").write_text(yaml.safe_dump({"cases": prepared}))
        (tmp_path / "skipped.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "skipped": skips}))
    benchmark.counted(tmp_path)
    assert capsys.readouterr().out.splitlines() == [line]
