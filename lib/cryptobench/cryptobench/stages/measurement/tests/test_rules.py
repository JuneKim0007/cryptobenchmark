"""The rules table: check_case's rows on one pulled file, check_run's rows on a run folder, and the count each case is held to."""
import json

import pytest
import yaml

from cryptobench.stages.measurement.session import blocks
from cryptobench.stages.measurement.validation import expectation, rules
from testkit.flows.launch_loop import pulled_file
from testkit.files import yaml_file

SINGLE = expectation.Expectation(None, None)
TIMING, ENERGY = expectation.Expectation("timing", 3), expectation.Expectation("energy", 3, 5)
RUN = {"passes": {"timing": {"samples": 3, "betweenSamples": "gcAndFinalizers"}, "energy": {"samples": 10, "minWindowSeconds": 5, "betweenSamples": "none"}}}


def planned(tmp_path, held=SINGLE):
    (tmp_path / "prepared.yaml").write_text(yaml.safe_dump({"cases": [{"id": "a", "harness": {"iterations": 4}}, {"id": "b"}]}))
    return held.planned(tmp_path / "prepared.yaml")


# (file options or None for no file, the expectation, the samples the launch asked) -> [(code, severity)], and the first detail
CASE_ROWS = [
    ("good-file", {}, SINGLE, None, [], None),
    ("no-file-no-data-and-nothing-after", None, SINGLE, None, [("no_data", "fail")], None),
    ("another-case-result-mismatch", {"name": "measure[b]"}, SINGLE, None, [("result_mismatch", "fail")], None),
    ("another-case-behind-an-androidx-prefix", {"name": "EMULATOR_measure[b]"}, SINGLE, None, [("result_mismatch", "fail")], None),
    ("own-case-behind-an-androidx-prefix", {"name": "DEBUGGABLE_EMULATOR_measure[a]"}, SINGLE, None, [], None),
    ("collapsed-sample-miscalibrated", {"repeat": 1, "runs": [38_000.0] * 3}, SINGLE, None, [("miscalibrated", "fail")],
     "measure[a]: 1 calls per sample, 0.038 ms a sample"),
    ("warmup-near-cap-a-note", {"warmup": 4_500_000}, SINGLE, None, [("warmup_near_cap", "note")], None),
    ("warmup-near-cap-unusable-samples-no-note", {"repeat": 1, "runs": [38_000.0] * 3, "warmup": 4_500_000}, SINGLE, None,
     [("miscalibrated", "fail")], None),
    ("pass-samples-met", {}, TIMING, None, [], None),
    ("pass-samples-missed", {"runs": [1600.0] * 2}, TIMING, None, [("sample_count", "fail")], None),
    ("relaunch-samples-met", {"runs": [1600.0] * 38}, expectation.Expectation("energy", 10, 5), 38, [], None),
    ("nothing-says-unchecked", {"runs": [1600.0] * 7}, SINGLE, None, [], None),
    ("single-pass-holds-the-prepared-iterations", {}, planned, None, [("sample_count", "fail")], "3 samples, 4 expected"),
]


@pytest.mark.parametrize("written, held, samples, codes, detail", [r[1:] for r in CASE_ROWS], ids=[r[0] for r in CASE_ROWS])
def test_check_case(tmp_path, written, held, samples, codes, detail):
    path = tmp_path / "a.json" if written is None else pulled_file(tmp_path / "a.json", **written)
    found = rules.check_case(rules.Result("process-1", "a", path, samples), held(tmp_path) if callable(held) else held)
    assert [(f.code, f.severity) for f in found] == codes
    assert detail is None or found[0].detail == detail


# what a case is held to: the record's run block, a single pass's prepared.yaml, a relaunch's count
HELD_ROWS = [
    ("of-the-energy-pass", lambda _t: expectation.of(RUN, "energy"), expectation.Expectation("energy", 10, 5)),
    ("of-no-pass-is-single", lambda _t: expectation.of(RUN, None), SINGLE),
    ("single-pass-prepared-iterations", lambda t: planned(t).iterations, {"a": 4}),
    ("a-pass-ignores-prepared-iterations", lambda t: planned(t, TIMING).iterations, {}),
    ("asked-the-entry-s-samples", lambda _t: rules.asked_samples({"samples": 3}), 3),
    ("asked-the-relaunch-s-samples", lambda _t: rules.asked_samples({"samples": 3, "relaunched": {"samples": 75}}), 75),
]


@pytest.mark.parametrize("held, value", [r[1:] for r in HELD_ROWS], ids=[r[0] for r in HELD_ROWS])
def test_held_to(tmp_path, held, value):
    assert held(tmp_path) == value


def run_folder(tmp_path, order, files, failed=(), *, repetition=1, sized=None, edit=None, energy=None, prepared=None, hooks_open=False, converted=None):
    """energy: the run's hook files by name, a str written as it is; prepared: prepared.yaml's document (None: the order's cases, a str written as
    it is, False: no file); converted: the case ids benchmark.json holds a row of (None: every case file's), a str written as it is."""
    into = tmp_path / "benchmark"
    (into / "cases").mkdir(parents=True)
    (into / "order.txt").write_text("".join(f"{case}\n" for case in order))
    for case in files:
        pulled_file(into / "cases" / f"{case}.json", name=f"measure[{case}]")
    rows = converted if isinstance(converted, str) else {"cases": [{"id": case} for case in (files if converted is None else converted)]}
    yaml_file(into / "benchmark.json", rows)
    for name, content in (energy or {}).items():
        text = content if isinstance(content, str) else yaml.safe_dump(content) if name.endswith(".yaml") else json.dumps(content)
        (into / name).write_text(text)
    if prepared is not False:
        written_plan(tmp_path, {"cases": [{"id": case} for case in order]} if prepared is None else prepared)
    record = None
    if edit:
        record = blocks.run_files(into, into)
        (into / "cases/b.json").write_text((into / "cases/b.json").read_text() + " ")
        (into / "order.txt").write_text("a\nb\n\n")
    return rules.RunFolder(tmp_path, into, into, repetition, tuple(failed), record, sized, hooks_open)


def written_plan(tmp_path, prepared):
    (tmp_path / "preparation").mkdir(exist_ok=True)
    (tmp_path / "preparation/prepared.yaml").write_text(prepared if isinstance(prepared, str) else yaml.safe_dump(prepared))


def long_run(tmp_path, **options):
    run = run_folder(tmp_path, ["a"], [], converted=["a"], **options)
    pulled_file(run.folder / "cases/a.json", runs=[1600.0] * 75)
    return run


def host_folder(tmp_path, files):
    into = tmp_path / "benchmark/process-1"
    into.mkdir(parents=True)
    (into / "benchmark.json").write_text("{}")
    written_plan(tmp_path, {"cases": [{"id": "a"}, {"id": "b"}]})
    for name in files:
        (into / name).write_text("a\nb\n")
    return rules.RunFolder(tmp_path, into, into.parent, 1, (), blocks.run_files(into, into.parent))


CRASHED_B = {"case": "b", "code": "crash", "class": "crash", "detail": "Process crashed."}
SHORT_A = {"energy-samples.yaml": {"cases": {"a": {"samples": 3, "windowSeconds": 1.0, "shortWindow": True}}}}
NOTES = {**SHORT_A, "energy.json": {"cases": {"b": {"valid": False, "invalid": ["window_uncovered"]}, "c": {"valid": False, "invalid": ["rails_gap"]},
                                              "d": {"valid": False, "invalid": ["rails_buffer_full"]}}}}
SHORT_BOTH = {**SHORT_A, "energy.json": {"cases": {"a": {"valid": False, "invalid": ["short_window"]}, "b": {"valid": False, "invalid": ["short_window"]}}}}
MEASURED = {"run": {"harness": {"energy": {"capture": "measured"}}}, "cases": [{"id": "a"}, {"id": "b"}]}
GATE = {"sensors": ["skin"], "kept": 36.0}
FREE, CAPPED = {"start": {}, "end": {}}, {"start": {"cpu7": 1800000}, "end": {}}


def gated(gate=GATE, ends=(30.0, 30.0), clocks=None):
    """thermal.json of cases a and b ending at ends on the skin sensor, its gate as given; clocks.yaml's cases when given."""
    files = {"thermal.json": {"gate": gate, "cases": {case: {"end": {"skin": end, "other": 50.0}} for case, end in zip("ab", ends)}}}
    return files | ({"clocks.yaml": {"cases": clocks}} if clocks is not None else {})


# (run folder, expectation, the finding fields compared) -> those fields of each finding; extra: other properties of the run
RUN_ROWS = [
    ("missing-case-named-given-up-case-not-extra-file-noted", lambda t: run_folder(t, ["a", "b", "c"], ["a", "x"], [CRASHED_B]), SINGLE,
     ("code", "case", "severity", "run"), [("case_missing", "c", "fail", "process-1"), ("case_extra", "x", "note", "process-1"),
                                            ("crash", "b", "fail", "process-1")],
     {"redone": ["b", "c"]}),
    ("a-reason-naming-another-case-marks-only-its-own", lambda t: run_folder(
        t, ["a", "b"], ["a"], [{"case": "b", "code": "hook_failed", "class": "hook", "detail": "the hook of a: broke"}]), SINGLE, None, None,
     {"gave_up": ["b"], "expected": ["a"]}),
    ("files-differ-name-the-case-and-a-run-file", lambda t: run_folder(t, ["a", "b"], ["a", "b"], edit=True), SINGLE, ("code", "case", "detail"),
     [("files_differ", "b", "cases/b.json: its digest differs"), ("files_differ", None, "order.txt: its digest differs")], {}),
    ("relaunched-samples-unsized-are-a-count-miss", long_run, ENERGY, ("code",), [("sample_count",)], {}),
    ("relaunched-samples-sized-count", lambda t: long_run(t, sized={"a": {"samples": 3, "relaunched": {"samples": 75}}}), ENERGY,
     ("code",), [], {}),
    ("later-process-held-to-its-entry", lambda t: long_run(t, repetition=2, sized={"a": {"samples": 75}}), ENERGY, ("code",), [], {}),
    ("later-process-missing-its-entry-count", lambda t: long_run(t, repetition=2, sized={"a": {"samples": 76}}), ENERGY,
     ("code",), [("sample_count",)], {}),
    ("an-invalid-window-is-absent-with-its-reasons", lambda t: run_folder(t, list("abcd"), list("abcd"), energy=NOTES), ENERGY,
     ("code", "scope", "case", "severity", "detail"),
     [("short_window", "pass", "a", "note", "1.0 s window kept below the minimum"), ("energy_case_invalid", "run", "b", "fail", "window_uncovered"),
      ("energy_case_invalid", "run", "c", "fail", "rails_gap"), ("energy_case_invalid", "run", "d", "fail", "rails_buffer_full")], {"redone": ["b", "c", "d"]}),
    ("energy-not-judged-in-the-timing-pass", lambda t: run_folder(t, list("abcd"), list("abcd"), energy=NOTES), TIMING, ("code",), [], {}),
    ("short-sized-noted-short-measured-absent", lambda t: run_folder(t, ["a", "b"], ["a", "b"], energy=SHORT_BOTH), ENERGY, ("code", "case"),
     [("short_window", "a"), ("energy_case_invalid", "a"), ("energy_case_invalid", "b")], {}),
    ("energy-wanted-without-energy-json", lambda t: run_folder(t, ["a", "b"], ["a", "b"], prepared=MEASURED), ENERGY, ("code", "case", "detail"),
     [("energy_failed", "a", "no energy.json"), ("energy_failed", "b", "no energy.json")], {}),
    ("energy-json-unreadable", lambda t: run_folder(t, ["a"], ["a"], prepared=MEASURED, energy={"energy.json": "{"}), ENERGY, ("code", "case"),
     [("energy_failed", "a")], {}),
    ("energy-entry-missing", lambda t: run_folder(t, ["a", "b"], ["a", "b"], prepared=MEASURED, energy={"energy.json": {"cases": {"a": {"valid": True}}}}),
     ENERGY, ("code", "case", "detail"), [("energy_failed", "b", "no entry in energy.json")], {}),
    ("energy-a-case-captures-none-wants-none", lambda t: run_folder(t, ["a"], ["a"], prepared={"cases": [{"id": "a"}]}), ENERGY, ("code",), [], {}),
    ("hook-files-wait-while-the-hooks-are-open", lambda t: run_folder(t, ["a"], ["a"], prepared=MEASURED, energy=gated(ends=(40.0,)), hooks_open=True),
     ENERGY, ("code",), [], {}),
    ("capped-in-a-gated-run-absent", lambda t: run_folder(t, ["a", "b"], ["a", "b"], energy=gated(clocks={"a": CAPPED, "b": FREE})), SINGLE,
     ("code", "case", "detail"), [("clock_capped", "a", "start: cpu7 1800000 kHz; end: none")], {}),
    ("caps-of-an-ungated-run-not-judged", lambda t: run_folder(t, ["a"], ["a"], energy=gated(gate=None, clocks={"a": CAPPED})), SINGLE,
     ("code",), [], {}),
    ("no-clock-readings-noted-never-guessed", lambda t: run_folder(t, ["a", "b"], ["a", "b"], energy=gated(clocks={"a": FREE})), SINGLE,
     ("code", "case", "severity"), [("clocks_unrecorded", None, "note")], {}),
    ("no-clocks-file-noted", lambda t: run_folder(t, ["a"], ["a"], energy=gated()), SINGLE, ("code", "case", "severity"),
     [("clocks_unrecorded", None, "note")], {}),
    ("ended-hot-on-the-gate-sensor-absent", lambda t: run_folder(t, ["a", "b"], ["a", "b"], energy=gated(ends=(36.0, 35.9), clocks={"a": FREE, "b": FREE})), SINGLE,
     ("code", "case", "detail"), [("temperature_discarded", "a", "ended at 36.0 C, at or above 36.0 C")], {}),
    ("unreadable-thermal-fails-the-whole-run", lambda t: run_folder(t, ["a"], ["a"], energy={"thermal.json": "{"}), SINGLE, ("code", "case"),
     [("temperature_discarded", None)], {"redone": []}),
    ("unreadable-clocks-of-a-gated-run-fail-it", lambda t: run_folder(t, ["a"], ["a"], energy=gated() | {"clocks.yaml": "a: ["}), SINGLE,
     ("code", "case"), [("clock_capped", None)], {}),
    ("no-plan-fails-the-whole-run-never-reads-as-empty", lambda t: run_folder(t, ["a"], ["a"], prepared=False), ENERGY, ("code", "case"),
     [("plan_missing", None)], {"redone": [], "codes": ["missing_file"]}),
    ("an-unreadable-plan-fails-the-whole-run", lambda t: run_folder(t, ["a"], ["a"], prepared="cases: ["), SINGLE, ("code", "case"),
     [("plan_missing", None)], {"redone": [], "codes": ["unreadable_yaml"]}),
    ("a-kept-case-benchmark-json-holds-no-row-of-is-absent", lambda t: run_folder(t, ["a", "b"], ["a", "b"], converted=["a"]), SINGLE,
     ("code", "case", "detail"), [("not_converted", "b", "no row in benchmark.json")], {"redone": ["b"]}),
    ("an-unreadable-benchmark-json-fails-the-whole-run", lambda t: run_folder(t, ["a"], ["a"], converted="{"), SINGLE, ("code", "case"),
     [("not_converted", None)], {"redone": []}),
    ("rows-wait-while-the-hooks-are-open", lambda t: run_folder(t, ["a"], ["a"], converted=[], hooks_open=True), SINGLE, ("code",), [], {}),
    ("host-folder-without-case-files", lambda t: host_folder(t, ()), SINGLE, ("code",), [], {"order": None}),
    ("host-folder-beside-its-order", lambda t: host_folder(t, ("order.txt",)), SINGLE, ("code",), [], {"order": None}),
]


@pytest.mark.parametrize("build, held, fields, found, extra", [r[1:] for r in RUN_ROWS], ids=[r[0] for r in RUN_ROWS])
def test_check_run(tmp_path, build, held, fields, found, extra):
    run = build(tmp_path)
    findings = rules.check_run(run, held)
    if fields:
        assert [tuple(getattr(f, name) for name in fields) for f in findings] == found
    properties = {"redone": lambda: rules.redone(findings, run.order), "gave_up": lambda: [c for c in run.order if run.gave_up(c)],
                  "expected": lambda: run.expected, "order": lambda: run.order,
                  "codes": lambda: [finding.detail.split(":")[0] for finding in findings]}
    assert {key: properties[key]() for key in extra} == extra
