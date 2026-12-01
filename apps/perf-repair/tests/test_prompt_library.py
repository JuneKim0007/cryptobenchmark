import pytest

from perfrepair.dto.prompt import CorrectionPrompt
from perfrepair.ai.runtime.prompt import PromptError, PromptLibrary
from cryptobench.shared import paths
from testkit.flows.perf_repair.model import LIBRARY

PACKAGED = paths.PROMPTS.path


def test_packaged_prompts_load_and_fill_only_declared_values():
    library = PromptLibrary.load()
    assert library.system("parse/algorithm-classify").text == (PACKAGED / "parse" / "algorithm-classify.system.md").read_text()
    filled = library.system("parse/grouping-assign", id_pattern="P", max_description=9).text
    assert "{id_pattern}" not in filled and "{max_description}" not in filled


def test_the_charter_corrects_with_the_rejection_template():
    correction = PromptLibrary.load().charter("parse/algorithm-classify", {}).correct(["a", "b"])
    assert isinstance(correction, CorrectionPrompt) and "- a" in correction.text and "- b" in correction.text


def override(folder, name, text):
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)
    return folder


# id, the call (given tmp_path) -> the refusal's line ({tmp} for the folder)
@pytest.mark.parametrize("call, line", [
    pytest.param(lambda t: PromptLibrary.load().system("parse/grouping-assign", id_pattern="P"), "value_mismatch: parse/grouping-assign missing ['max_description'], unexpected []", id="a-declared-value-missing"),
    pytest.param(lambda t: PromptLibrary.load().system("shared/rejection", problems="x"), "lifetime_mismatch: shared/rejection lives for a turn, asked as a run", id="a-turn-prompt-as-a-system-prompt"),
    pytest.param(lambda t: PromptLibrary.load().system("nope"), "prompt_unknown: nope (known: parse/algorithm-classify, parse/grouping-assign, review, select, shared/rejection)", id="an-unknown-prompt"),
    pytest.param(lambda t: PromptLibrary.load(override(t, "parse/algorithm-clasify.system.md", "typo")), "prompt_unknown: {tmp}/parse/algorithm-clasify.system.md matches no prompt in prompts.yaml (known: parse/algorithm-classify.system.md, parse/grouping-assign.system.md, review.system.md, select.system.md, shared/rejection.turn.md)", id="a-stray-override-file"),
    pytest.param(lambda t: PromptLibrary.load(override(t, "parse/grouping-assign.system.md", "no placeholders")), "placeholder_missing: {tmp}/parse/grouping-assign.system.md lacks {id_pattern}, {max_description}",
                 id="an-override-must-keep-declared-placeholders"),
])
def test_refused(tmp_path, call, line):
    with pytest.raises(PromptError) as e:
        call(tmp_path)
    assert str(e.value).replace(str(tmp_path), "{tmp}") == line


def test_an_override_replaces_by_file_name(tmp_path):
    override(tmp_path, "parse/algorithm-classify.system.md", "mine")
    library = PromptLibrary.load(tmp_path)
    assert (library.system("parse/algorithm-classify").text, library.source("parse/algorithm-classify")) == (
        "mine", tmp_path / "parse" / "algorithm-classify.system.md")


# id, two charters -> how many distinct fingerprints they have
@pytest.mark.parametrize("pair, distinct", [
    pytest.param(lambda t: (LIBRARY.charter("parse/algorithm-classify", {"x": 1, "y": 2}), LIBRARY.charter("parse/algorithm-classify", {"y": 2, "x": 1})),
                 1, id="a-schema-in-another-key-order"),
    pytest.param(lambda t: (LIBRARY.charter("parse/algorithm-classify", {"x": 1, "y": 2}), LIBRARY.charter("parse/algorithm-classify", {"x": 2})),
                 2, id="another-schema"),
    pytest.param(lambda t: (LIBRARY.charter("parse/algorithm-classify", {"x": 1, "y": 2}), PromptLibrary.load(
        override(t, "shared/rejection.turn.md", "again: {problems}")).charter("parse/algorithm-classify", {"x": 1, "y": 2})), 2,
                 id="another-rejection-turn"),
    pytest.param(lambda t: (LIBRARY.charter("parse/algorithm-classify", {}), PromptLibrary.load(override(
        t, "parse/algorithm-classify.system.md", (PACKAGED / "parse" / "algorithm-classify.system.md").read_text())).charter(
        "parse/algorithm-classify", {})), 1, id="a-byte-equal-copy-of-a-packaged-prompt"),
])
def test_fingerprint(tmp_path, pair, distinct):
    assert len({c.fingerprint for c in pair(tmp_path)}) == distinct


def test_a_charter_records_each_prompt_source_and_hashes_none_of_them(tmp_path):
    (tmp_path / "parse").mkdir()
    (tmp_path / "parse" / "algorithm-classify.system.md").write_text((PACKAGED / "parse" / "algorithm-classify.system.md").read_text())
    packaged = PromptLibrary.load().charter("parse/algorithm-classify", {})
    copied = PromptLibrary.load(tmp_path).charter("parse/algorithm-classify", {})
    assert dict(packaged.sources) == {"parse/algorithm-classify": "packaged", "shared/rejection": "packaged"}
    assert dict(copied.sources)["parse/algorithm-classify"] == str(tmp_path / "parse" / "algorithm-classify.system.md")
    assert packaged.fingerprint == copied.fingerprint and packaged == copied
