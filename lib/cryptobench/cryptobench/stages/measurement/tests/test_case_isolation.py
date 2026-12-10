"""One process per case over a fake instrumentation: one case aborts its process, the others still produce results."""
import json
import pathlib

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement import case_files
from cryptobench.stages.measurement.session import blocks, case_isolation, variant_order
from cryptobench.stages.measurement.session import measure as measure_session
from cryptobench.shared.errors.failures import CommandError
from cryptobench.stages.measurement.validation import rules
from cryptobench.stages.measurement.validation.expectation import Expectation
from testkit.fakes.device import OK, UNGATED, Phone, jetpack_case, listed


class Stale(Phone):
    """The pulled file of `stale` names the cases `written`: an earlier result the device kept, or none."""

    def __init__(self, folder, stale, written, **options):
        super().__init__(folder, **options)
        self.stale, self.stale_written, self.serving = stale, written, False

    def instrument(self, test_class, *arguments, step="instrument"):
        self.serving = self.stale in arguments
        return super().instrument(test_class, *arguments, step=step)

    def pulled(self, remote, local, check):
        if remote == self.data and self.serving:
            pathlib.Path(local).write_text(json.dumps({"context": {}, "benchmarks": [jetpack_case(c) for c in self.stale_written]}))
            return OK
        return super().pulled(remote, local, check)


class Offline(Phone):
    """The device goes offline at the data clear after case b launched."""

    def shell(self, command):
        if command.startswith(f"rm -f {self.data}") and "instrument CryptoBenchmark b" in self.log:
            raise measure_session.DeviceError("adb shell: device offline")
        return super().shell(command)


def stale_kept(tmp_path):
    (tmp_path / "benchmark/cases").mkdir(parents=True)
    (tmp_path / "benchmark/cases/old.json").write_text("{}")


def pulled_plan(tmp_path):
    def pull(_process):
        (tmp_path / "preparation").mkdir(exist_ok=True)
        (tmp_path / "preparation/prepared.yaml").write_text("cases:\n- {id: a, harness: {iterations: 2}}\n- {id: b}\n")
    return pull


def seeded(processes, phone, cases):
    assert [named for _test, named in phone.ran if named] == [case for process in processes for case in process.cases]
    for process in processes:
        assert process.cases == variant_order.shuffled(5)(process.repetition, list(cases))
        assert (process.into / "order.txt").read_text().split() == process.cases
        assert [b["name"] for b in json.loads(process.data.read_text())["benchmarks"]] == [f"measure[{c}]" for c in process.cases]
    assert processes[0].cases != processes[1].cases


def merged_from_the_kept_case_files(processes, _phone, _cases):
    process, = processes
    kept = [json.loads((process.into / "cases" / f"{case}.json").read_text()) for case in ("a", "b")]
    assert process.data.read_text() == json.dumps({"context": kept[0]["context"], "benchmarks": [b for d in kept for b in d["benchmarks"]]}, indent=1)


def refused_stale(named):
    return {"data": ["measure[a]", "measure[c]"], "problems": [f"case_failed: b: rule: result_mismatch: the pulled benchmarkData.json names {named}, not measure[b]"],
            "case_files": ["a.json", "c.json"], "rejected_files": ["b.json", "why.yaml"]}


# (phone, cases, plan options, repetitions, setup, raised) -> expect; check: a named check over the processes
ROWS = {
    "a-case-that-kills-its-process-loses-only-itself": (Phone, ("a", "crash", "b", "hang"), {"crash": ("crash",), "hang": ("hang",)}, {}, 1, None, None, {
        "data": ["measure[a]", "measure[b]"], "problem_codes": [["case_failed", "crash"], ["case_failed", "hang"]], "force_stop": True,
        "case_files": ["a.json", "b.json"]}),
    "the-merged-file-is-the-kept-case-files-and-a-file-there-is-never-deleted": (Phone, ("a", "b"), {}, {}, 1, stale_kept, None, {
        "stale": "{}", "check": merged_from_the_kept_case_files}),
    "an-error-ending-the-session-keeps-every-case-measured-before-it": (Offline, ("a", "b", "c"), {}, {}, 1, None,
                                                                         (measure_session.DeviceError, "device offline"), {"data": ["measure[a]", "measure[b]"]}),
    "a-seeded-order-is-the-launch-order-written-beside-them": (Phone, tuple("abcdefgh"), {}, {"order": variant_order.shuffled(5)}, 2, None, None,
                                                               {"check": seeded}),
    "a-pulled-result-naming-another-case-is-refused": (lambda f, **o: Stale(f, "b", ["a"], **o), ("a", "b", "c"), {}, {}, 1, None, None,
                                                       refused_stale("measure[a]")),
    "a-pulled-result-naming-no-benchmark-is-refused": (lambda f, **o: Stale(f, "b", [], **o), ("a", "b", "c"), {}, {}, 1, None, None,
                                                       refused_stale("no benchmark")),
    "a-case-failing-a-rule-once-its-plan-is-pulled-is-launched-again": (Phone, ("a", "b"), {}, {"pull_plan": pulled_plan, "arguments": ()}, 1, None, None, {
        "ran": ["a", "b", "a"], "problems": ["case_failed: a: rule: sample_count: 1 samples, 2 expected"],
        "relaunched": [{"case": "a", "attempt": 1, "code": "sample_count"}], "data": ["measure[b]"], "rejected": 2,
        "whys": [1, 2], "attempts": {"a": 2, "b": 1}}),
}


@pytest.mark.parametrize("phone, cases, knobs, options, repetitions, setup, raised, expect", ROWS.values(), ids=ROWS.keys())
def test_a_session(tmp_path, phone, cases, knobs, options, repetitions, setup, raised, expect):
    device, problems = phone(tmp_path, cases=cases, **knobs), []
    if setup:
        setup(tmp_path)
    order = options.get("order", listed)
    extra = {"pull_plan": options["pull_plan"](tmp_path)} if "pull_plan" in options else {}
    plan = measure_session.Plan("CryptoBenchmark", options.get("arguments", ("-e", "x", "y")), order, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), **extra)
    into = (lambda r: tmp_path / "benchmark" / f"process-{r}") if repetitions > 1 else (lambda _r: tmp_path / "benchmark")
    with kept_in(problems):
        if raised:
            with pytest.raises(raised[0], match=raised[1]):
                measure_session.run_session(device, plan, repetitions, [], into, problems)
            processes = []
        else:
            processes = measure_session.run_session(device, plan, repetitions, [], into, problems)
    data, rejected = tmp_path / "benchmark/benchmarkData.json", tmp_path / "rejected"
    checks = {
        "data": lambda: [b["name"] for b in json.loads(data.read_text())["benchmarks"]], "problems": lambda: problems,
        "problem_codes": lambda: [line.split(": ")[:2] for line in problems], "force_stop": lambda: "force-stop" in device.log,
        "case_files": lambda: sorted(p.name for p in (processes[0].into / "cases").iterdir() if p.name != "old.json"),
        "stale": lambda: (tmp_path / "benchmark/cases/old.json").read_text(),
        "rejected_files": lambda: sorted(p.name for p in next(rejected.iterdir()).joinpath("process-1").iterdir()),
        "ran": lambda: [named for _test, named in device.ran], "relaunched": lambda: processes[0].relaunched,
        "rejected": lambda: len(list(rejected.iterdir())), "whys": lambda: sorted(yaml.safe_load(w.read_text())["attempt"] for w in rejected.rglob("why.yaml")),
        "attempts": lambda: processes[0].attempts,
    }
    if "check" in expect:
        expect["check"](processes, device, cases)
    assert {key: checks[key]() for key in expect if key != "check"} == {key: value for key, value in expect.items() if key != "check"}
    assert "rejected_files" not in expect or len(list(rejected.iterdir())) == 1


# (the kept run's order.txt, its absent cases in the order a finding names them) -> the launches, or the refusal
AGAIN_ROWS = [
    ("absent-cases-in-the-run-s-seeded-order", "c a b", ["b", "a"], ["a", "b"]),
    ("a-case-outside-the-order-refused", "a b", ["x", "a"], "order_unknown: x: not in "),
]


@pytest.mark.parametrize("order, redo, expect", [row[1:] for row in AGAIN_ROWS], ids=[row[0] for row in AGAIN_ROWS])
def test_a_run_measured_again_launches_its_absent_cases_only_in_its_own_order(tmp_path, order, redo, expect):
    device, into = Phone(tmp_path, cases=tuple(order.split())), tmp_path / "benchmark"
    case_files.opened(into)
    case_files.ordered(into, order.split())
    for case in order.split():
        case_files.path(into, case).write_text(json.dumps({"context": {}, "benchmarks": [jetpack_case(case)]}))
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None))
    finding = rules.Finding("result_mismatch", rules.CASE, "process-1", None, "", rules.FAIL)
    process = measure_session.Process(1, into, redo={case: [finding] for case in redo})
    if isinstance(expect, str):
        with pytest.raises(CommandError, match=expect):
            measure_session.one_process(device, plan, process, [], 1, [])
        assert device.ran == []
        return
    measure_session.one_process(device, plan, process, [], 1, [])
    assert [named for _test, named in device.ran] == expect and process.cases == order.split()


def test_a_redo_plan_naming_a_case_outside_the_kept_run_s_order_stops_the_session_order_unknown(tmp_path):
    device, into = Phone(tmp_path, cases=("a", "b")), tmp_path / "benchmark"
    case_files.opened(into)
    case_files.ordered(into, ["a", "b"])
    entry = {"repetition": 1, "folder": ".", "problems": [], "relaunched": [], "failed": [], "files": {}}
    record = {"schemaVersion": blocks.SCHEMA, "block": 1, "processes": [entry]}
    paths.Measurement(into).block(1).parent.mkdir(parents=True)
    paths.Measurement(into).block(1).write_text(yaml.safe_dump(record))
    finding = rules.Finding("result_mismatch", rules.CASE, "process-1", "x", "", rules.FAIL)
    redo = blocks.Blocks(into, 1, 1, {}, None, lambda _entry: [], {1: {"x": [finding]}})
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), blocks=redo)
    with pytest.raises(CommandError, match="order_unknown: x: not in "):
        measure_session.run_session(device, plan, 1, [], lambda _r: into, [])
    assert device.ran == []


def test_the_listing_is_the_planned_cases_in_order():
    listing = "".join(f"INSTRUMENTATION_STATUS: test=measure[{case}]\n" for case in ("a", "crash", "b", "hang"))
    assert case_isolation.listed(listing + listing) == ["a", "crash", "b", "hang"]


def test_one_data_file_from_many_cases_keeps_the_first_context_in_the_order_given(tmp_path):
    case_files.opened(tmp_path)
    for case, n in (("x", 1), ("y", 2), ("z", 3)):
        case_files.path(tmp_path, case).write_text(json.dumps({"context": {"n": n}, "benchmarks": [{"name": case}]}))
    case_files.merge(tmp_path, ["y", "x"], tmp_path / "benchmarkData.json")
    assert json.loads((tmp_path / "benchmarkData.json").read_text()) == {"context": {"n": 2}, "benchmarks": [{"name": "y"}, {"name": "x"}]}
