import sys

import pytest

from cryptobench.shared.results import run_inputs  # noqa: E402
from failure import reported  # noqa: E402

BASE = "schemaVersion: 1\nselection: {testSet: sets/a.yaml}\nrun: {seed: 1, phases: [WARM]}\nproviders: {bundled: [{artifact: 'g:a:1', create: a.X}]}\n"


def digests(tmp_path, text=BASE, test_set="include: []\n"):
    (tmp_path / "sets").mkdir(exist_ok=True)
    (tmp_path / "sets" / "a.yaml").write_text(test_set)
    (tmp_path / "global.yaml").write_text(text)
    return run_inputs.digests(tmp_path / "global.yaml")


def test_a_comment_or_key_order_changes_nothing(tmp_path):
    first = digests(tmp_path)
    reordered = "# note\nrun: {phases: [WARM], seed: 1}\nschemaVersion: 1\nselection: {testSet: sets/a.yaml}\n" \
                "providers: {bundled: [{create: a.X, artifact: 'g:a:1'}]}\n"
    assert digests(tmp_path, reordered) == first


def test_the_bundled_list_is_its_own_input(tmp_path):
    first = digests(tmp_path)
    added = digests(tmp_path, BASE.replace("create: a.X}]", "create: a.X}, {artifact: 'g:b:2', create: a.Y}]"))
    assert added["bundled"] != first["bundled"] and added["config"] == first["config"]


def test_the_config_covers_its_test_set(tmp_path):
    first = digests(tmp_path)
    assert digests(tmp_path, BASE.replace("seed: 1", "seed: 2"))["config"] != first["config"]
    changed = digests(tmp_path, test_set="include: [{type: Mac}]\n")
    assert changed["config"] != first["config"] and changed["bundled"] == first["bundled"]


def test_analysis_shows_results_and_reruns_nothing(tmp_path):
    first = digests(tmp_path)
    assert digests(tmp_path, BASE + "analysis: {units: {latency: us}, charts: []}\n") == first


def test_a_named_test_set_that_is_missing_is_refused(tmp_path, capsys):
    (tmp_path / "global.yaml").write_text(BASE)
    with pytest.raises(SystemExit) as stopped, reported():
        run_inputs.digests(tmp_path / "global.yaml")
    assert stopped.value.code == 1
    assert f"missing_file: {tmp_path / 'sets/a.yaml'} (selection.testSet)" in capsys.readouterr().err


def test_no_test_set_named_is_no_refusal(tmp_path):
    (tmp_path / "global.yaml").write_text("schemaVersion: 1\n")
    assert set(run_inputs.digests(tmp_path / "global.yaml")) == {"bundled", "config"}


def test_the_digests_of_a_fixed_global_file_and_test_set_are_these_values(tmp_path):
    assert digests(tmp_path) == {"bundled": "299170fda670cf70f09d93a6d25d8ec35542abb1ed4f22d41178e23565c8f1df",
                                 "config": "853d6854752ed57cb56db296bf6b60611c69047614c30f78998e2ff8bb3a5485"}


def test_the_config_digest_alone_is_the_one_in_digests_and_none_for_an_absent_file(tmp_path):
    assert run_inputs.config_digest(tmp_path / "global.yaml") is None
    first = digests(tmp_path)
    assert run_inputs.config_digest(tmp_path / "global.yaml") == first["config"]
