"""energy/capture.py's rule: a case overrides the run, the run overrides none; prepared cases inherit the run capture."""
import pytest

import energy  # noqa: E402
from capture import capture  # noqa: E402


@pytest.mark.parametrize("case, run, chosen", [(None, None, "none"), ({"harness": {"energy": {"capture": "dry"}}}, None, "dry"),
                                               ({"harness": {}}, "measured", "measured")], ids=["nothing-none", "the-case-s", "the-run-s"])
def test_capture(case, run, chosen):
    assert (capture(case, run) if run else capture(case)) == chosen


def test_prepared_cases_inherit_the_run_capture(tmp_path):
    prepared = tmp_path / "prepared.yaml"
    prepared.write_text("run: {harness: {energy: {capture: dry}}}\n"
                        "cases:\n- {id: a}\n- {id: b, harness: {energy: {capture: measured}}}\n")
    assert energy.captures(prepared) == {"a": "dry", "b": "measured"}
