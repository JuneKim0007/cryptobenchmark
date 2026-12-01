"""discover's report lines: config's warnings and skips each by its code (a skip as Kotlin's Skip text, code first), one config_summary
counting by code, then probe_counted and catalogue_identified with the unnamed entries listed in unidentified.yaml."""
import pytest
import yaml

from cryptobench.shared.log import problems as run_problems
from cryptobench.stages.discovery import discover
from testkit.capture import log_records
from testkit.files import tree
from testkit.kotlin_source import kotlin_source

SKIP_TEXT = '${provider ?: "*"} ${type ?: "*"} ${name ?: "*"}: ${caseId?.let { "$it: " } ?: ""}$reason'
EMPTY = "schemaVersion: 1\nproviders: {}\n"
CAPTURE = {"providers": [{"name": "SUN", "version": "17", "origin": "platform", "services": [{}, {}]},
                         {"name": "BC", "version": "1.78", "origin": "bundled", "services": [{}]}]}


def report(*skipped, warnings=()):
    return {"schemaVersion": 2, "warnings": list(warnings), "skipped": list(skipped)}


def summary(t):
    discover.summary(t / "effective.yaml")


def counted(t):
    discover.counted(t / "probe.yaml", t / "effective.yaml", t)
    return yaml.safe_load((t / "unidentified.yaml").read_text())


# id, files, the call (its return kept), the lines, the problems kept, the return
ROWS = [
    ("config-summary-by-code",
     {"effective.yaml": "schemaVersion: 1\nproviders: {BC: {Cipher: {AES: {}}}}\n", "report.yaml": report(
         {"stage": "config", "provider": "BC", "type": "Cipher", "name": "RC4", "code": "no_match", "reason": "nothing on this device matches the include"},
         {"stage": "config", "provider": "BC", "type": "Mac", "name": "M", "code": "no_match"}, warnings=["override_matches_nothing: Cipher X"])},
     summary, ["override_matches_nothing: Cipher X", "no_match: BC Cipher RC4: nothing on this device matches the include", "no_match: BC Mac M",
               "config_summary: 1 entries, 2 skipped (no_match: 2), 1 warnings (override_matches_nothing: 1)"],
     ["override_matches_nothing: Cipher X"], None),
    ("skip-is-kotlin-skip-text",
     {"effective.yaml": EMPTY, "report.yaml": report({"stage": "preparation", "provider": "BC", "type": "Cipher", "name": "AES",
                                                     "caseId": "Cipher_AES_x", "code": "keystore_unsupported", "reason": "no key"})},
     summary, ["keystore_unsupported: BC Cipher AES: Cipher_AES_x: no key", "config_summary: 0 entries, 1 skipped (keystore_unsupported: 1), 0 warnings"],
     [], None),
    ("counted-and-unidentified",
     {"probe.yaml": CAPTURE, "effective.yaml": {"providers": {"SUN": {"MessageDigest": {"SHA-256": {}}, "Cipher": {"NoSuchAlgorithm": {}}}}}},
     counted, ["probe_counted: 2 providers (1 bundled: BC 1.78), 3 services",
               "catalogue_identified: 1 identified, 1 not in catalogues; listed in {t}/unidentified.yaml"],
     [], {"schemaVersion": 1, "entries": [{"provider": "SUN", "type": "Cipher", "name": "NoSuchAlgorithm"}]}),
]


@pytest.mark.parametrize("files, call, lines, problems, returned", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_report_lines(tmp_path, files, call, lines, problems, returned):
    kept = []
    with run_problems.kept_in(kept), log_records("lines") as said:
        assert call(tree(tmp_path, files)) == returned
    assert (said, kept) == ([line.format(t=tmp_path) for line in lines], problems)


def test_the_skip_row_follows_kotlins_skip_text():
    assert f'"[$stage] {SKIP_TEXT}"' in kotlin_source(("records", "main", "Skip.kt"))
