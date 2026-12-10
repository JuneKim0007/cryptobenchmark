"""Block ranges, identity differences and the partial move-aside a resumed publish makes."""
import pathlib, re, types

import pytest

from cryptobench.shared import paths

from cryptobench.shared.results import identity, layout
from cryptobench.stages.measurement.session import blocks


@pytest.mark.parametrize("runs, size, ranges", [
    (7, 2, [(1, 1, 2), (2, 3, 4), (3, 5, 6), (4, 7, 7)]), (3, 10, [(1, 1, 3)]), (3, 1, [(1, 1, 1), (2, 2, 2), (3, 3, 3)]),
], ids=["the-last-shorter", "one-block-larger-than-the-run", "blocks-of-one"])
def test_ranges(runs, size, ranges):
    assert blocks.ranges(runs, size) == ranges


BEFORE = {"schema": 1, "run": {"seed": 0, "launchRetries": 2}, "selection": "s", "code": "c", "device": {"release": "16"}, "order": {"scheme": "i"}}


@pytest.mark.parametrize("after, changed", [
    ({**BEFORE, "run": {"seed": 1, "launchRetries": 2, "warmup": {}}, "code": "d", "device": {"release": "17"}},
     ["code", "device.release", "run.seed", "run.warmup"]),
    (dict(BEFORE), []),
], ids=["run-and-device-keys-by-their-dotted-name", "unchanged"])
def test_changed(after, changed):
    assert identity.changed(BEFORE, after) == changed


def test_the_timed_code_digest_covers_every_pattern():
    assert len(identity.timed_code()) == 64


def test_every_guide_file_the_apk_carries_is_timed_code():
    repo = paths.repo()
    gradle = (repo.gradle_root / "gradle/guide-resources.gradle").read_text()
    carried = set(re.findall(r"'([^']+\.yaml)'", gradle[gradle.index("if (catalogues)"):gradle.index("if (!guideTables)")]))
    assert carried and carried <= {pattern.rsplit("/", 1)[1] for pattern in repo.timed_code if pattern.startswith("algorithms/")}


# (a file edited after the first digest) -> the identity fields that change
RUNNER_EDITS = [
    ("a-runner-edit-changes-only-code-runner", "runner/session/launch.py", ["code.runner"]),
    ("bytecode-is-not-code", "runner/session/__pycache__/launch.cpython-314.pyc", []),
    ("a-test-edit-is-not-another-run", "runner/session/tests/test_launch.py", []),
]


@pytest.mark.parametrize("edited, changed", [row[1:] for row in RUNNER_EDITS], ids=[row[0] for row in RUNNER_EDITS])
def test_only_code_a_measuring_run_executes_is_its_identity(tmp_path, edited, changed):
    repo = types.SimpleNamespace(root=tmp_path, library=tmp_path / "lib", timed_code=("timed/*",), runner_code=("runner/**/*.py",),
                                 runner_left_out=paths.repo().runner_left_out)
    for name in ("timed/Bench.kt", "runner/session/launch.py", "runner/session/tests/test_launch.py"):
        written(tmp_path / name)
    before = identity.code(repo)
    written(tmp_path / edited, "edited")
    assert identity.changed({"code": before}, {"code": identity.code(repo)}) == changed


def written(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_a_publish_keeps_the_kept_paths_in_place_and_moves_everything_beside_them(tmp_path, capsys):
    target = tmp_path / "device"
    for name in ("manifest.yaml", "configuration/effective.yaml", "benchmark/process-1/cases/a.json", "benchmark/process-2/cases/a.json",
                 "benchmark/blocks/block-1.yaml", "benchmark/benchmark.json"):
        written(target / name)
    kept = (pathlib.PurePosixPath("benchmark/process-1"), pathlib.PurePosixPath("benchmark/blocks/block-1.yaml"))
    into = layout.supersede(target, "keep", kept)
    left = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file() and "superseded" not in p.parts)
    moved = sorted(p.relative_to(into).as_posix() for p in into.rglob("*") if p.is_file())
    assert left == ["benchmark/blocks/block-1.yaml", "benchmark/process-1/cases/a.json"]
    assert moved == ["benchmark/benchmark.json", "benchmark/process-2/cases/a.json", "configuration/effective.yaml", "manifest.yaml"]
    assert "run_superseded" in capsys.readouterr().out
