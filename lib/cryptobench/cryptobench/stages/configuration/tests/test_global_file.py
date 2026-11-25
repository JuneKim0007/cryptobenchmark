import pathlib
import sys

import pytest

from cryptobench.stages.configuration import global_file
from failure import reported  # noqa: E402


def test_a_named_config_that_is_missing_is_refused_by_where_it_was_named(tmp_path, monkeypatch, capsys):
    absent = tmp_path / "absent.yaml"
    monkeypatch.setenv("CRYPTOBENCH_CONFIG", str(absent))
    with pytest.raises(SystemExit) as stopped, reported():
        global_file.global_config(None)
    assert stopped.value.code == 1
    assert f"missing_file: {absent} (CRYPTOBENCH_CONFIG)" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stopped, reported():
        global_file.global_config(str(absent))
    assert stopped.value.code == 1
    assert f"missing_file: {absent} (--config)" in capsys.readouterr().err


def test_the_argument_comes_before_the_environment_which_comes_before_the_defaults(tmp_path, monkeypatch):
    named, other = tmp_path / "named.yaml", tmp_path / "other.yaml"
    named.write_text(""), other.write_text("")
    monkeypatch.setenv("CRYPTOBENCH_CONFIG", str(named))
    assert global_file.global_config(None) == named.resolve()
    assert global_file.global_config(str(other)) == other.resolve()
    monkeypatch.delenv("CRYPTOBENCH_CONFIG")
    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(global_file.paths, "repo", lambda: global_file.paths.Repo(tmp_path / "repo"))
    with pytest.raises(SystemExit) as stopped, reported():
        global_file.global_config(None)
    assert stopped.value.code == 1


def test_a_named_config_expands_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    named = tmp_path / "named.yaml"
    named.write_text("")
    assert global_file.global_config("~/named.yaml") == named.resolve()
    monkeypatch.setenv("CRYPTOBENCH_CONFIG", "~/named.yaml")
    assert global_file.global_config(None) == named.resolve()


def test_a_home_folder_that_cannot_be_found_is_missing_file(monkeypatch):
    monkeypatch.delenv("CRYPTOBENCH_CONFIG", raising=False)
    with pytest.raises(global_file.CommandError, match=r"^missing_file: ~nosuchuser_cb/g.yaml \(--config\)$"):
        global_file.global_config("~nosuchuser_cb/g.yaml")


def test_a_composition_is_refused_since_the_authored_reader_merges_no_layers(tmp_path):
    composition = tmp_path / "energy.yaml"
    composition.write_text("schemaVersion: 1\nlayers: [base.yaml]\n")
    with pytest.raises(global_file.CommandError, match="^not_supported: .*energy.yaml lists layers; the pipeline reads a single global.yaml$"):
        global_file.global_config(str(composition))
