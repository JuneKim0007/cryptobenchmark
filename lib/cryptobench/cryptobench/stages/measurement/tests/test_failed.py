"""Every producer of a case's failure goes through failed.failure: one record with its class and one line; the instrumentation's words give
crash, launch_timeout or test_failed."""
import types

import pytest

from cryptobench.shared.device import timeouts
from cryptobench.shared.device.instrumentation import Failed
from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature, failed, launch, skips

CRASHED = "INSTRUMENTATION_RESULT: shortMsg=Process crashed.\nINSTRUMENTATION_CODE: 0\n"
NOT_LAUNCHED = "INSTRUMENTATION_FAILED: Could not launch the app\n"
FAILED_TEST = "There was 1 failure:\nFAILURES!!!\nTests run: 1,  Failures: 1\n"


def device(output=None, raised=None):
    def instrument(*_a, **_k):
        if raised:
            raise raised
        return output
    return types.SimpleNamespace(shell=lambda _c: "", instrument=instrument, report=lambda o: o.strip().splitlines()[-1], data="/d",
                                 force_stop=lambda: None, pull_optional=lambda *_a: None)


@pytest.mark.parametrize("output, kind", [(CRASHED, "crash"), (NOT_LAUNCHED, "launch_timeout"), (FAILED_TEST, "test_failed")])
def test_the_instrumentation_s_words_give_the_failure_class(output, kind, tmp_path):
    assert Failed("T", output).kind == kind
    found = case_isolation.launch_case(device(output), "T", (), "a", tmp_path / "a.json")
    assert (found.case, found.code, found.cls) == ("a", kind, kind) and found.line.startswith(f"case_failed: a: {kind}: ")


def test_a_case_past_its_ceiling_is_a_timeout(tmp_path):
    found = case_isolation.launch_case(device(raised=timeouts.StepTimeout("timeout: case ran past 1 s: adb")), "T", (), "a", tmp_path / "a.json")
    assert found.record == {"case": "a", "code": "timeout", "class": "timeout", "detail": "case ran past 1 s: adb"}


def test_a_hook_failure_is_class_hook():
    found = launch.hook_failed("a", types.SimpleNamespace(), "before_case", RuntimeError("broke"))
    assert (found.cls, found.code) == ("hook", "hook_failed") and found.line == "case_failed: a: hook: hook_failed: SimpleNamespace.before_case: RuntimeError: broke"


def test_the_discard_limit_is_class_temperature():
    gate = object.__new__(dynamic_temperature.DynamicTemperature)
    gate.settings = types.SimpleNamespace(discard_limit=3, on_discard_limit="skip")
    found = gate.discard_limit_reached("a")
    assert found.record == {"case": "a", "code": "temperature_discard_limit", "class": "temperature", "detail": "3 runs discarded"}


def test_a_skip_keeps_its_line_and_every_case_reads_records():
    skip = failed.failure("a", "keystore_unsupported", failed.SKIPPED)
    assert skip.line == "case_skipped: a: keystore_unsupported"
    assert skips.every_case([skip]) and not skips.every_case([skip, failed.failure("b", "crash", failed.CRASH)]) and not skips.every_case([])


def test_a_record_reads_back_as_the_failure_it_was_written_from_and_a_class_must_be_known():
    found = failed.failure("a", "sample_count", failed.RULE, "1 samples, 2 expected")
    assert failed.of(found.record) == found
    with pytest.raises(ValueError):
        failed.failure("a", "x", "other")
