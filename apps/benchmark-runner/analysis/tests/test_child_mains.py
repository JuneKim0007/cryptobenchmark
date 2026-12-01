"""Each analysis child's bad input ends in one coded line and its code's exit, no traceback."""
import json
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
CASE = json.loads((HERE / "fixture_benchmark.json").read_text())["cases"][0]


@pytest.mark.process
@pytest.mark.parametrize("script, content, code", [
    ("analyze.py", "{not json", "invalid_json"),
    ("analyze.py", json.dumps({"cases": [dict(CASE, metrics={})]}), "missing_field"),
    ("run_counts.py", "{not json", "invalid_json"),
    ("credibility.py", "{not json", "invalid_json"),
    ("charts.py", "{not json", "invalid_json"),
], ids=["analyze-invalid-json", "analyze-no-runs", "run-counts-invalid-json", "credibility-invalid-json", "charts-invalid-json"])
def test_bad_input_is_one_coded_line(tmp_path, script, content, code):
    data = tmp_path / "benchmark.json"
    data.write_text(content)
    arguments = {"analyze.py": [str(data), str(tmp_path / "out")], "charts.py": [str(data), "", "", str(tmp_path / "results")]}.get(
        script, [str(tmp_path / "out"), str(data)])
    done = subprocess.run([sys.executable, str(HERE.parent / script), *arguments], capture_output=True, text=True)
    assert done.returncode not in (0, 70) and "Traceback" not in done.stderr
    assert done.stderr.strip().splitlines()[-1].startswith(f"error: {code}: ")
