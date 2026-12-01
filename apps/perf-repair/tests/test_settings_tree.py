"""The facade's read of perfrepair.yaml: real parsers, its pointers, unknown keys refused, every file-valued row covered."""
import pytest
import yaml
from perfrepair.guide.settings_tree import PARSERS, llm_tree, packaged_catalogs
from perfrepair.inputs.table import ROWS, Row

APP = "tests/fixtures/app"


def tree(tmp_path, document):
    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(document))
    return llm_tree(path)


def test_every_file_valued_row_has_its_parser():
    assert {r.key for r in ROWS if isinstance(r, Row) and r.path} == set(PARSERS)


def stray_prompt(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "stray.md").write_text("x")


def targets_file(tmp_path):
    (tmp_path / "t.yaml").write_text(yaml.safe_dump([{"path": "a"}]))


# id, the folder's files, perfrepair.yaml -> its pointers (key, path under tmp, kind) and problems ({tmp} for the folder)
@pytest.mark.parametrize("files, document, read", [
    pytest.param(targets_file, {"apps": {"targets": "t.yaml"}}, ([("apps.targets", "t.yaml", "targets"), ("apps.targets[0]", "a", "target")], ["no_targets: apps.targets in {tmp}/p.yaml: 1 candidates, none an app"]),
                 id="the-targets-file-and-its-entries-are-pointers"),
    pytest.param(None, {"device": {"id": 3}, "apps": {"targets": ["x"]}}, ([("apps.targets[0]", "x", "target")], ["invalid: device.id 3, a non-empty string (file {tmp}/p.yaml)", "no_targets: apps.targets in {tmp}/p.yaml: 1 candidates, none an app"]), id="an-error-row-with-a-bad-value-is-a-problem"),
    pytest.param(stray_prompt, {"paths": {"prompts": "prompts"}, "apps": {"targets": ["x"]}}, ([("paths.prompts", "prompts", "overridden"), ("apps.targets[0]", "x", "target")], [
        "invalid: paths.prompts {tmp}/prompts: prompt_unknown: {tmp}/prompts/stray.md matches no prompt in prompts.yaml (known: "
        "parse/algorithm-classify.system.md, parse/grouping-assign.system.md, review.system.md, select.system.md, shared/rejection.turn.md)", "no_targets: apps.targets in {tmp}/p.yaml: 1 candidates, none an app"]),
                 id="a-prompts-folder-with-a-stray-file-is-caught-by-its-parser"),
    pytest.param(None, {"run": {"id": "one"}}, ([], ["placement: run.id is no perfrepair.yaml key; set run.id in the settings index, or guide --run-id ({tmp}/p.yaml)"]), id="a-moved-key-is-the-one-problem"),
])
def test_tree(tmp_path, files, document, read):
    if files:
        files(tmp_path)
    got = tree(tmp_path, document)
    assert ([(p.key, p.path.relative_to(tmp_path).as_posix(), p.kind) for p in got.pointers],
            [p.replace(str(tmp_path), "{tmp}") for p in got.problems]) == read


def test_the_packaged_catalogs_are_listed_from_the_package():
    assert {p.name for p in packaged_catalogs()} >= {"screening.yaml", "criteria.yaml", "prompts.yaml"}
