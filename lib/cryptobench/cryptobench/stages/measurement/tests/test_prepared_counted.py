"""prepared_counted: one line from prepared.yaml and skipped.yaml, the variants and the skips by code."""
import yaml

from cryptobench.stages.measurement import benchmark


def test_the_line_counts_cases_by_variant_and_skips_by_code(tmp_path, capsys):
    (tmp_path / "prepared.yaml").write_text(yaml.safe_dump({"cases": [{"id": "a", "variant": "fixed"}, {"id": "b", "variant": "notFixed"},
                                                                       {"id": "c", "variant": "fixed"}]}))
    (tmp_path / "skipped.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "skipped": [{"caseId": "d", "code": "keystore_unsupported"},
                                                                                            {"caseId": "e", "code": "keystore_unsupported"}]}))
    benchmark.counted(tmp_path)
    assert capsys.readouterr().out.splitlines() == [
        "prepared_counted: 3 cases (fixed: 2, notFixed: 1), 2 skipped (keystore_unsupported: 2); see skipped.yaml"]


def test_nothing_prepared_yet_is_zero_cases(tmp_path, capsys):
    benchmark.counted(tmp_path)
    assert capsys.readouterr().out == "prepared_counted: 0 cases, 0 skipped\n"
