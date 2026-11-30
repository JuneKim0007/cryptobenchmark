"""analyze.py and the summary charts.py writes, run by path, against their goldens (UPDATE_GOLDEN=1 rewrites them)."""
import json
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
FIXTURE, PREPARED = HERE / "fixture_benchmark.json", HERE / "fixture_prepared.yaml"
CASES = json.loads(FIXTURE.read_text())["cases"]


def script(name, *arguments):
    return subprocess.run([sys.executable, str(HERE.parent / name), *map(str, arguments)], capture_output=True, text=True)


@pytest.fixture(scope="module")
def analysed(tmp_path_factory):
    into = tmp_path_factory.mktemp("analysed")
    return into, script("analyze.py", FIXTURE, into), script("charts.py", FIXTURE, PREPARED, "", into / "results")


# id, the read over the fixture or the two runs, its value
READS = [
    ("fixture-keeps-runtime-and-cases", lambda _a: sorted({"runtime", "cases"} & set(json.loads(FIXTURE.read_text()))), ["cases", "runtime"]),
    ("fixture-covers-every-chart-path", lambda _a: {"ENCRYPT", "DIGEST", "COMPUTE_MAC", "SIGN"} <= {c["operation"] for c in CASES}, True),
    ("fixture-has-a-sized-encrypt", lambda _a: any(c["inputSize"] and c["operation"] == "ENCRYPT" for c in CASES), True),
    ("fixture-has-a-multi-run-case", lambda _a: any(len(c["metrics"]["timeNs"]["runs"]) > 1 for c in CASES), True),
    ("analyze-exits-0", lambda a: a[1].returncode, 0),
    ("charts-exits-0", lambda a: a[2].returncode, 0),
    ("analyze-reports-a-case-count", lambda a: "cases=" in a[1].stdout, True),
    *((f"{chart}-is-a-real-chart", lambda a, chart=chart: (a[0] / chart).stat().st_size >= 5000, True)
      for chart in ("throughput.png", "latency.png", "stability.png")),
]


@pytest.mark.process
@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in READS])
def test_run(analysed, read, value):
    assert read(analysed) == value


@pytest.mark.process
@pytest.mark.parametrize("name, written", [("summary.md", "summary.md"), ("chart_summary.md", "results/chart/adhoc/summary.md")])
def test_summary_golden(analysed, golden, name, written):
    golden(name, (analysed[0] / written).read_text())
