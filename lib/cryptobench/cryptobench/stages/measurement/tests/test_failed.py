"""Every producer of a case's failure goes through failed.failure: one record with its class and one line; the instrumentation's words give
crash, launch_timeout or test_failed."""
import types

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.device import timeouts
from cryptobench.shared.device.instrumentation import Failed
from cryptobench.stages.measurement import benchmark
from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature, failed, launch, skips
from cryptobench.stages.measurement.validation import rules

CRASHED = "INSTRUMENTATION_RESULT: shortMsg=Process crashed.\nINSTRUMENTATION_CODE: 0\n"
NOT_LAUNCHED = "INSTRUMENTATION_FAILED: Could not launch the app\n"
FAILED_TEST = "There was 1 failure:\nFAILURES!!!\nTests run: 1,  Failures: 1\n"


def device(output="OK (1 test)\n", raised=None):
    def instrument(*_a, **_k):
        if raised:
            raise raised
        return output
    return types.SimpleNamespace(shell=lambda _c: "", instrument=instrument, report=lambda o: o.strip().splitlines()[-1], data="/d",
                                 force_stop=lambda: None, pull_optional=lambda *_a: None)


def launched(output=None, raised=None):
    return lambda tmp_path, _monkeypatch: case_isolation.launch_case(device(output, raised), "T", (), "a", tmp_path / "a.json")


def attempted(held=True, verdict=None, findings=()):
    """Launches.attempts with no retry over a gate that holds or not and gives verdict, and a rules check that finds findings."""
    def produce(tmp_path, monkeypatch):
        monkeypatch.setattr(rules, "check_case", lambda *_a: list(findings))
        gate = types.SimpleNamespace(hold=lambda _c: held, take_start=lambda: None, verdict=lambda *_a: verdict, discard_limit=3)
        unit = tmp_path / "unit"
        paths.RunTree(unit).rejected.mkdir(parents=True)
        plan = types.SimpleNamespace(gate=gate, retries=0, sizing=None, arguments=(), unit=unit, test_class="T",
                                     expectation=types.SimpleNamespace(planned=lambda _p: None))
        process = types.SimpleNamespace(launched=lambda _c: 1, relaunch=lambda *_a: None, into=paths.RunTree(unit).benchmark.root / "process-1",
                                        repetition=1, start_reading=None, end_reading=None)
        return launch.Launches(device(), plan, process, "a", [], tmp_path / "a.json").attempts()
    return produce


def discarded(_tmp_path, _monkeypatch):
    gate = object.__new__(dynamic_temperature.DynamicTemperature)
    gate.settings = types.SimpleNamespace(discard_limit=3, on_discard_limit="skip")
    return gate.discard_limit_reached("a", ["temperature_discarded"] * 2 + ["clock_capped"])


def dry_skipped(tmp_path, capsys):
    calls, preparation = tmp_path / "calls.yaml", tmp_path / "preparation"
    calls.write_text("{}\n")
    paths.Preparation(preparation).skipped.parent.mkdir(parents=True)
    paths.Preparation(preparation).skipped.write_text(yaml.safe_dump(
        {"schemaVersion": 2, "skipped": [{"stage": "preparation", "caseId": "a", "code": "keystore_unsupported"}]}))
    benchmark.dry_skips("INSTRUMENTATION_STATUS: test=capture[a]\nINSTRUMENTATION_STATUS: test=capture[b]\n", calls, preparation, alone=False)
    return capsys.readouterr().out.strip()


RULE = rules.Finding("sample_count", rules.CASE, "process-1", "a", "1 samples, 2 expected", rules.FAIL)
SKIP = failed.failure("a", "keystore_unsupported", failed.SKIPPED)


# (producer, (code, class, detail) or an exception, line, the whole line or its start)
@pytest.mark.parametrize("produce, record, line, whole", [
    (launched(CRASHED), ("crash", "crash", "INSTRUMENTATION_CODE: 0"), "case_failed: a: crash: ", False),
    (launched(NOT_LAUNCHED), ("launch_timeout", "launch_timeout", "INSTRUMENTATION_FAILED: Could not launch the app"), "case_failed: a: launch_timeout: ", False),
    (launched(FAILED_TEST), ("test_failed", "test_failed", "Tests run: 1, Failures: 1"), "case_failed: a: test_failed: ", False),
    (launched(raised=timeouts.StepTimeout("timeout: case ran past 1 s: adb")), ("timeout", "timeout", "case ran past 1 s: adb"), "case_failed: a: timeout: case ran past 1 s: adb", False),
    (lambda *_a: launch.hook_failed("a", types.SimpleNamespace(), "before_case", RuntimeError("broke")), ("hook_failed", "hook", "SimpleNamespace.before_case: RuntimeError: broke"),
     "case_failed: a: hook: hook_failed: SimpleNamespace.before_case: RuntimeError: broke", False),
    (discarded, ("temperature_discard_limit", "temperature", "3 runs discarded (temperature_discarded: 2, clock_capped: 1)"),
     "case_failed: a: temperature: temperature_discard_limit: 3 runs discarded (temperature_discarded: 2, clock_capped: 1)", False),
    (attempted(findings=[RULE]), ("sample_count", "rule", "1 samples, 2 expected"), "case_failed: a: rule: sample_count: 1 samples, 2 expected", False),
    (attempted(held=False), ("temperature_unreadable", "temperature", ""), "case_failed: a: temperature: temperature_unreadable", False),
    (attempted(verdict=dynamic_temperature.UNREADABLE), ("temperature_unreadable", "temperature", "after the run"),
     "case_failed: a: temperature: temperature_unreadable: after the run", False),
    (lambda *_a: SKIP, ("keystore_unsupported", "skipped", ""), "case_skipped: a: keystore_unsupported", True),
    (lambda *_a: failed.failure("a", "sample_count", failed.RULE, "1 samples, 2 expected"), ("sample_count", "rule", "1 samples, 2 expected"),
     "case_failed: a: rule: sample_count: 1 samples, 2 expected", True),
    (lambda *_a: failed.failure("a", "x", "other"), ValueError, None, None),
], ids=["crash", "launch-timeout", "test-failed", "timeout", "hook", "discard-limit", "rule", "unreadable-before", "unreadable-after",
        "skip-keeps-its-line", "a-known-class-direct", "unknown-class-refused"])
def test_each_producer_makes_one_record_and_its_line(tmp_path, monkeypatch, produce, record, line, whole):
    if isinstance(record, type):
        with pytest.raises(record):
            produce(tmp_path, monkeypatch)
        return
    found = produce(tmp_path, monkeypatch)
    assert found.record == {"case": "a", "code": record[0], "class": record[1], "detail": record[2]}
    assert found.line == line if whole else found.line.startswith(line)


@pytest.mark.parametrize("output, kind", [(CRASHED, "crash"), (NOT_LAUNCHED, "launch_timeout"), (FAILED_TEST, "test_failed")])
def test_the_instrumentation_s_words_give_the_failure_class(output, kind):
    assert Failed("T", output).kind == kind


@pytest.mark.parametrize("failures, every", [([SKIP], True), ([SKIP, failed.failure("b", "crash", failed.CRASH)], False), ([], False)],
                         ids=["all-skipped", "one-failed", "none"])
def test_every_case_skipped(failures, every):
    assert skips.every_case(failures) is every


def test_a_dry_skip_is_one_case_skipped_line(tmp_path, capsys):
    assert dry_skipped(tmp_path, capsys) == "case_skipped: a: keystore_unsupported"
