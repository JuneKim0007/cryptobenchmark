"""discover.summary is the one logger of config's warnings and skips: each skip keeps its code, then one config_summary line by code."""
import yaml

from cryptobench.shared.log import problems as run_problems
from cryptobench.stages.discovery import discover


def test_each_skip_keeps_its_code_and_the_summary_counts_by_code(tmp_path, capsys):
    (tmp_path / "effective.yaml").write_text("schemaVersion: 1\nproviders: {BC: {Cipher: {AES: {}}}}\n")
    (tmp_path / "report.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "warnings": ["override_matches_nothing: Cipher X"], "skipped": [
        {"stage": "config", "provider": "BC", "type": "Cipher", "name": "RC4", "code": "no_match", "reason": "nothing on this device matches the include"},
        {"stage": "config", "provider": "BC", "type": "Mac", "name": "M", "code": "no_match"}]}))
    problems = []
    with run_problems.kept_in(problems):
        discover.summary(tmp_path / "effective.yaml")
    out = capsys.readouterr().out.splitlines()
    assert out[1:3] == ["no_match: BC Cipher RC4: nothing on this device matches the include", "no_match: BC Mac M"]
    assert out[-1] == "config_summary: 1 entries, 2 skipped (no_match: 2), 1 warnings (override_matches_nothing: 1)"
    assert problems[0] == "override_matches_nothing: Cipher X"


def test_a_skip_line_is_kotlin_s_skip_text_with_its_code_first(tmp_path, capsys):
    import re
    from cryptobench.shared import paths
    template = re.search(r'override fun toString\(\): String =\s*"\[\$stage\] (.*)"', (paths.repo().root / "apps/benchmark/modules/records/src/main/kotlin/Skip.kt").read_text()).group(1)
    assert template == '${provider ?: "*"} ${type ?: "*"} ${name ?: "*"}: ${caseId?.let { "$it: " } ?: ""}$reason'
    skip = {"stage": "preparation", "provider": "BC", "type": "Cipher", "name": "AES", "caseId": "Cipher_AES_x", "code": "keystore_unsupported", "reason": "no key"}
    kotlin = "BC Cipher AES: Cipher_AES_x: keystore_unsupported: no key"
    (tmp_path / "effective.yaml").write_text("schemaVersion: 1\nproviders: {}\n")
    (tmp_path / "report.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "warnings": [], "skipped": [skip]}))
    discover.summary(tmp_path / "effective.yaml")
    assert capsys.readouterr().out.splitlines()[0] == "keystore_unsupported: " + kotlin.replace("keystore_unsupported: ", "", 1)
