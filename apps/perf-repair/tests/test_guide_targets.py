"""The guide over apps.targets: the device stage once, each app isolated, a line per app, reuse by inputs; scripted model, no device."""
import json
import shutil
from pathlib import Path

import pytest
import yaml
from testkit.flows.perf_repair.model import guide_ends, LIBRARY
from testkit.flows.perf_repair.names import APP, LATENCY

from cryptobench.shared.document.document import read_json
from cryptobench.shared.errors.failures import BenchmarkRunError
from cryptobench.shared.paths import AppTree
from perfrepair.ai.runtime.gateway.claude_cli import ClaudeCliError
from perfrepair.ai.select.command import dry_run
from perfrepair.app.facts.path_id import path_id
from perfrepair.app.facts.target_set import resolve_targets
from perfrepair.dto.perf_mode import PerfMode
from perfrepair.guide import app_steps as guide_steps, finished
from perfrepair.repair import __main__ as repair_command
from perfrepair.guide.command import main as guide_main
from perfrepair.guide.device_steps import _measured as measured_by_targets
from perfrepair.guide.state import Guide
from perfrepair.guide.targets import run_targets
from perfrepair.inputs.check import target_path, target_perf
from perfrepair.result.modes import mode_of
from testkit.capture import log_records
from testkit.flows.perf_repair.stage import pipeline_runs
from testkit.flows.perf_repair.steps import Keep
from testkit.flows.perf_repair.targets import step_names, target_ends


class Go:
    """One guide over the named apps (a, b, c copies of the fixture app): go's keywords, and its own patch first (given base, monkeypatch)."""

    def __init__(self, names, patch=None, **kw):
        self.names, self.patch, self.kw = names, patch, kw


def ends(base, names, *outcomes):
    """The expected target ends: each named app's (id, outcome, code)."""
    return [(path_id(at(base, n)), *o) for n, o in zip(names, outcomes)]


def at(base, name):
    """The named copy of the fixture app, whether or not it is still there."""
    return (base.tmp / "apps" / name).resolve()


def touch_source(base, patch):
    source = sorted((at(base, "a") / "src").rglob("*.java"))[0]
    source.write_text(source.read_text() + "\n")


def touch_scopes(base, patch):
    scopes = AppTree(base.run_dir, path_id(at(base, "a"))).scopes
    scopes.write_text(scopes.read_text() + "\n")


def remove_b(base, patch):
    shutil.rmtree(at(base, "b"))


def another_scoper(base, patch):
    patch.setattr(finished, "scoper_version", lambda: "another scoper")


def another_harness(base, patch):
    patch.setenv("FAKE_HARNESS", "another harness")


def failing_device(base, patch):
    patch.setenv("FAKE_EXIT", "3")


def gate_rejects_a(base, patch):
    real = repair_command.validate_edits
    patch.setattr(repair_command, "validate_edits", lambda doc, app, scopes: ["bad"] if app == path_id(at(base, "a")) else real(doc, app, scopes))


def dossier_bug_in_a(base, patch):
    real, a = guide_steps.dossier, path_id(at(base, "a"))

    def buggy(device, app_id, *rest, **kw):
        if app_id == a:
            raise TypeError("a bug")
        return real(device, app_id, *rest, **kw)
    patch.setattr(guide_steps, "dossier", buggy)


class Failing:
    def start(self, *_):
        raise ClaudeCliError("usage limit reached")


A_CALLS = Keep("a-calls", lambda b: b.calls(at(b, "a")))


OK, REUSED = ("ok", None), ("reused", None)

# id, the steps (a Go, or a change given base and monkeypatch), the read of (base, each Go's (exit, events), stderr), its value (a callable
# takes base)
FLOWS = [
    ("every-app-reaches-its-last-step-and-the-device-stage-runs-once", [Go("ab")],
     lambda b, r, err: (r[0][0], [step_names(r[0][1]).count(s) for s in ("prerequisites", "grouping", "harness", "summary")], target_ends(r[0][1])),
     lambda b: (0, [1, 1, 2, 1], ends(b, "ab", OK, OK))),
    ("a-new-target-is-the-only-app-that-runs", [Go("a"), A_CALLS, Go("ab")],
     lambda b, r, err: (r[1][0], b.calls(at(b, "a")) - b.kept, b.calls(at(b, "b")), target_ends(r[1][1]), step_names(r[1][1]).count("harness")),
     lambda b: (0, 0, 1, ends(b, "ab", REUSED, OK), 1)),
    ("nothing-changed-runs-no-app-and-asks-nothing", [Go("a"), A_CALLS, Go("a")],
     lambda b, r, err: (r[1][0], b.calls(at(b, "a")) - b.kept, target_ends(r[1][1])), lambda b: (0, 0, ends(b, "a", REUSED))),
    ("a-changed-source-runs-that-app-again-and-only-it", [Go("ab"), touch_source, Go("ab")],
     lambda b, r, err: target_ends(r[1][1]), lambda b: ends(b, "ab", OK, REUSED)),
    ("changed-scopes-or-a-changed-scoper-run-the-app-again", [Go("a"), touch_scopes, Go("a"), another_scoper, Go("a"), Go("a")],
     lambda b, r, err: [target_ends(e) for _, e in r[1:]], lambda b: [ends(b, "a", OK), ends(b, "a", OK), ends(b, "a", REUSED)]),
    ("a-changed-harness-digest-runs-the-app-again", [Go("a"), A_CALLS, another_harness, Go("a"), Go("a")],
     lambda b, r, err: ([target_ends(e) for _, e in r[1:]], b.calls(at(b, "a")) - b.kept), lambda b: ([ends(b, "a", OK), ends(b, "a", REUSED)], 0)),
    ("an-explicit-app-runs-even-when-nothing-changed", [Go("a"), Go("a", reuse=False)],
     lambda b, r, err: (target_ends(r[1][1]), step_names(r[1][1]).count("harness")), lambda b: (ends(b, "a", OK), 1)),
    ("a-missing-target-says-why-and-the-others-go-on-and-its-results-stay", [Go("b"), remove_b, Go("ba")],
     lambda b, r, err: (r[1][0], AppTree(b.run_dir, path_id(at(b, "b"))).dossiers.is_file(), target_ends(r[1][1])),
     lambda b: (1, True, [(path_id(at(b, "b")), "stop", "target_missing"), (path_id(at(b, "a")), "ok", None)])),
    ("a-stop-code-is-recorded-and-the-loop-continues", [Go("ab", conversations=dry_run()), Go("ab", conversations=dry_run())],
     lambda b, r, err: ([c for c, _ in r], [[o for _, *o in target_ends(e)] for _, e in r], read_json(AppTree(b.run_dir, path_id(at(b, "a"))).finished)["outcome"]),
     lambda b: ([1, 0], [[["stop", "no_replacement"]] * 2, [["reused", None]] * 2], "no_replacement")),
    ("a-gate-rejection-is-recorded-and-the-loop-continues", [Go("ab", patch=gate_rejects_a)],
     lambda b, r, err: (r[0][0], target_ends(r[0][1])), lambda b: (1, ends(b, "ab", ("stop", "edit_invalid"), OK))),
    ("a-bug-in-one-app-is-logged-and-the-others-go-on", [Go("ab", patch=dossier_bug_in_a)],
     lambda b, r, err: (r[0][0], target_ends(r[0][1]), [line for line in err.splitlines() if line.startswith("error: ")]),
     lambda b: (70, ends(b, "ab", ("stop", "bug"), OK), ["error: bug: TypeError: a bug"])),
    ("a-provider-failure-stops-the-whole-loop", [Go("abc", conversations=Failing())],
     lambda b, r, err: (r[0][0], target_ends(r[0][1]), list(AppTree(b.run_dir, path_id(at(b, "b"))).root.glob("*"))),
     lambda b: (1, ends(b, "abc", ("stop", "replace_failed"), ("not_run", None), ("not_run", None)), [])),
    ("measured-apps-end-in-a-summary-across-them-and-are-reused", [Go("ab", device=True), failing_device, Go("ab", device=True)],
     lambda b, r, err: ([c for c, _ in r], sorted(read_json(b.run_dir / "summary.json")["apps"]), target_ends(r[1][1])),
     lambda b: ([0, 0], sorted([path_id(at(b, "a")), path_id(at(b, "b"))]), ends(b, "ab", REUSED, REUSED))),
    ("a-dry-record-does-not-answer-for-a-measured-run", [Go("a"), Go("a", device=True)],
     lambda b, r, err: (r[1][0], step_names(r[1][1]).count("report")), lambda b: (0, 1)),
    ("a-target-with-its-own-perf-mode-uses-it-in-its-dossier-and-its-record", [Go("ab", app_modes="b-throughput")],
     lambda b, r, err: (r[0][0], [(read_json(AppTree(b.run_dir, path_id(at(b, n))).dossiers)["perfMode"],
                                   read_json(AppTree(b.run_dir, path_id(at(b, n))).finished)["inputs"]["perfMode"]) for n in "ab"]),
     lambda b: (0, [(["latency"], "latency"), (["throughput"], "throughput")])),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_targets(base, monkeypatch, capsys, steps, read, value):
    for name in {n for step in steps if isinstance(step, Go) for n in step.names}:
        base.app(name)
    results = []
    for step in steps:
        if isinstance(step, Keep):
            base.kept = step.read(base)
        elif isinstance(step, Go):
            if step.patch:
                step.patch(base, monkeypatch)
            kw = dict(step.kw)
            if kw.get("app_modes") == "b-throughput":
                kw["app_modes"] = {at(base, "b"): mode_of(PerfMode.parse(["throughput"]))}
            results.append(base.go([at(base, n) for n in step.names], **kw))
        else:
            step(base, monkeypatch)
    assert read(base, results, capsys.readouterr().err) == value(base)


def a_scoper_package_with_no_code(base, patch, fake):
    patch.setattr(finished, "SCOPER", ("app", "moved"))


def a_gone_host_root(base, patch, fake):
    fake(root=base.tmp / "gone")


def an_older_host(base, patch, fake):
    patch.setattr(finished, "identify", lambda *_: {"deviceId": "d"})


# id, the change -> the exit and the coded error line before any app (its code and words up to the first path)
REFUSED = [
    ("a-scoper-package-with-no-code", a_scoper_package_with_no_code, (66, "error: missing_file: ")),
    ("a-host-root-that-is-gone", a_gone_host_root, (78, "error: invalid: no apps/benchmark-runner/pipeline.py under ")),
    ("an-older-host-without-the-digest", an_older_host, (1, "error: identify_failed: pipeline --identify reports no harness digest")),
]


@pytest.mark.parametrize("change, refusal", [pytest.param(*row[1:], id=row[0]) for row in REFUSED])
def test_refused_before_any_app(base, monkeypatch, capsys, fake_pipeline, change, refusal):
    a = base.app("a")
    change(base, monkeypatch, fake_pipeline)
    code, _ = base.go([a])
    [line] = [line for line in capsys.readouterr().err.splitlines() if line.startswith("error: ")]
    assert (code, line[:len(refusal[1])], base.calls(a)) == (*refusal, 0)


def empty_folder(base):
    (base.tmp / "empty").mkdir()
    return base.tmp / "empty"


def a_file(base):
    (base.tmp / "a-file").write_text("x")
    return Path(base.tmp / "a-file")


@pytest.mark.parametrize("target, code", [(empty_folder, "app_failed"), (a_file, "target_missing")],
                         ids=["a-folder-that-is-no-project-says-why-in-its-line", "a-path-that-is-a-file-is-a-missing-target"])
def test_a_target_that_is_no_app(base, target, code):
    path = target(base)
    found, events = base.go([path])
    assert (found, target_ends(events)) == (1, [(path_id(path), "stop", code)])


def test_a_device_stage_stop_runs_no_app(tmp_path):
    g = Guide(tmp_path, None, LATENCY, dry_run(), LIBRARY, echo=lambda _: None)
    with log_records("events") as events:
        assert run_targets(g, [APP], False, True) == 1
    assert guide_ends(events) == [("prerequisites", "stop", "missing_results")]


def test_targets_yaml_is_written_and_a_path_entry_that_is_no_app_is_its_stop(base):
    a = base.app("a")
    readme = base.tmp / "readme"
    readme.mkdir()
    found = resolve_targets([str(a), str(readme)], base.tmp / "perfrepair.yaml")
    g = Guide(base.run_dir, None, LATENCY, base.answer, LIBRARY, echo=lambda _: None, target_set=found)
    with log_records("events") as events:
        assert run_targets(g, [t.path for t in found.apps], False, True) == 1
    assert target_ends(events) == [(path_id(readme), "stop", "not_android_project"), (path_id(a), "ok", None)]
    doc = yaml.safe_load((base.run_dir / "targets.yaml").read_text())
    assert doc == found.document() and doc["skipped"][0]["entry"] == {"path": str(readme)}


def test_the_benchmark_must_measure_every_targets_selection():
    a, b = Path("/a"), Path("/b")
    g = Guide(None, None, LATENCY, None, LIBRARY, targets=(a, b), app_modes={b: mode_of(PerfMode.parse(["memAlloc"]))})
    assert measured_by_targets(g).keys == ("latency", "memAlloc")
    assert measured_by_targets(Guide(None, None, LATENCY, None, LIBRARY, targets=(a,))).keys == ("latency",)


def last_apps(results):
    """The apps the last guide run on the only device folder under results ended."""
    [log] = results.glob("*/log/events.jsonl")
    events = [json.loads(e) for e in log.read_text().splitlines()]
    return [e["app"] for e in events if e["run"] == events[-1]["run"] and (e["stage"], e["step"], e["event"]) == ("guide", "target", "end")]


def settings(tmp_path, **apps):
    path = tmp_path / "perfrepair.yaml"
    path.write_text(yaml.safe_dump({"apps": apps}))
    return path


def command(device, config):
    return ["--device-results", str(device), "--agent", "dry-run", "--perfrepair-config", str(config)]


def test_no_app_and_no_targets_is_a_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        guide_main(command(tmp_path, settings(tmp_path)))
    assert e.value.code == 2 and "--app (or apps.targets in perfrepair.yaml)" in capsys.readouterr().err


def test_a_string_target_is_a_targets_file_and_a_missing_one_is_a_coded_error(tmp_path, capsys):
    assert guide_main(command(tmp_path, settings(tmp_path, targets="one"))) == 66
    assert f"error: missing_file: apps.targets file {tmp_path.resolve() / 'one'}" in capsys.readouterr().err


def test_targets_take_a_bare_string_or_a_path_and_app_narrows_to_one(tmp_path, capsys, monkeypatch):
    shutil.copytree(APP, tmp_path / "rel")
    absolute = tmp_path / "abs"
    shutil.copytree(APP, absolute)
    # the same applicationId twice would merge them into one target
    (absolute / "src" / "main" / "AndroidManifest.xml").write_text('<manifest package="other" />')
    config = settings(tmp_path, targets=["rel", {"path": str(absolute)}, "rel"])
    results = tmp_path / "results"
    text = yaml.safe_load(config.read_text())
    global_yaml = tmp_path / "global.yaml"
    global_yaml.write_text("schemaVersion: 1\nselection: {testSet: x.yaml}\nproviders: {bundled: []}\n")
    text["apps"]["perfMode"] = ["latency", "throughput"]
    config.write_text(yaml.safe_dump(text))
    args = ["--agent", "dry-run", "--perfrepair-config", str(config), "--results-root", str(results), "--config", str(global_yaml)]
    assert guide_main(args) == 1
    assert sorted(last_apps(results)) == sorted([path_id(tmp_path / "rel"), path_id(absolute)])
    # a probe, then the benchmark: neither folder is a project, so the base selection
    assert len(pipeline_runs(results)) == 2
    assert guide_main(["--app", str(absolute), *args]) == 1
    assert last_apps(results) == [path_id(absolute)]


@pytest.mark.parametrize("entry,want", [("x", None), ({"path": "x"}, None), ({"path": "x", "perfMode": "all"}, "generic"),
                                        ({"path": "x", "perfMode": ["energy"]}, "energy")])
def test_a_target_entry_reads_its_own_perf_mode(entry, want):
    got = target_perf(entry)
    assert target_path(entry) == "x" and (got.name if got else None) == want


def test_a_bad_target_perf_mode_warns_like_any_bad_targets(tmp_path, capsys):
    with pytest.raises(SystemExit):
        guide_main(command(tmp_path, settings(tmp_path, targets=[{"path": "x", "perfMode": "fast"}])))
    assert "invalid_ignored: apps.targets" in capsys.readouterr().err


def test_no_entry_that_is_an_app_stops_before_any_device_step(tmp_path, capsys, monkeypatch):
    (tmp_path / "readme").mkdir()
    (tmp_path / "readme" / "README.md").write_text("x")
    config = settings(tmp_path, targets=["readme", {"root": "readme"}])
    assert guide_main(["--agent", "dry-run", "--perfrepair-config", str(config), "--results-root", str(tmp_path / "results")]) == 1
    assert "error: no_targets: " in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


def test_guide_config_expands_the_home_folder_once_and_a_missing_one_is_refused(tmp_path, monkeypatch, capsys):
    from cryptobench.shared.digest.tree import file_digest
    from perfrepair.guide import command
    monkeypatch.setenv("HOME", str(tmp_path))
    global_yaml = tmp_path / "g.yaml"
    global_yaml.write_text("schemaVersion: 1\nproviders: {bundled: []}\n")
    (tmp_path / "perfrepair.yaml").write_text("{}\n")
    handed = []
    monkeypatch.setattr(command, "run_targets", lambda base, *_rest, **_kw: handed.append(base) or 0)
    args = ["--app", str(APP), "--agent", "dry-run", "--perfrepair-config", str(tmp_path / "perfrepair.yaml"), "--results-root", str(tmp_path / "results")]
    assert guide_main([*args, "--config", "~/g.yaml"]) == 0
    assert handed[0].config == global_yaml.resolve() and file_digest(handed[0].config) == file_digest(global_yaml) is not None
    assert guide_main([*args, "--config", "~/absent.yaml"]) != 0
    assert "error: missing_file: ~/absent.yaml (--config)" in capsys.readouterr().err
