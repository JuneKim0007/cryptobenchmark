"""analyze.py and the summary charts.py writes, run by path, against their goldens (UPDATE_GOLDEN=1 rewrites them)."""
import json
import pathlib
import subprocess
import sys

import pytest
from testkit.compare import Band

HERE = pathlib.Path(__file__).resolve().parent
FIXTURE, PREPARED = HERE / "fixture_benchmark.json", HERE / "fixture_prepared.yaml"
CASES = json.loads(FIXTURE.read_text())["cases"]


def script(name, *arguments):
    return subprocess.run([sys.executable, str(HERE.parent / name), *map(str, arguments)], capture_output=True, text=True)


@pytest.fixture(scope="module")
def analysed(tmp_path_factory):
    into = tmp_path_factory.mktemp("analysed")
    return into, script("analyze.py", FIXTURE, into), script("charts.py", FIXTURE, PREPARED, "", into / "results")


# id, the read of the fixture, its value: the fixture keeps every path the scripts draw
FIXTURE_READS = [
    ("keeps-runtime-and-cases", lambda: sorted({"runtime", "cases"} & set(json.loads(FIXTURE.read_text()))), ["cases", "runtime"]),
    ("covers-every-chart-path", lambda: sorted({"ENCRYPT", "DIGEST", "COMPUTE_MAC", "SIGN"} & {c["operation"] for c in CASES}),
     ["COMPUTE_MAC", "DIGEST", "ENCRYPT", "SIGN"]),
    ("has-a-sized-encrypt", lambda: sum(bool(c["inputSize"]) and c["operation"] == "ENCRYPT" for c in CASES), Band(lo=1)),
    ("has-a-multi-run-case", lambda: max(len(c["metrics"]["timeNs"]["runs"]) for c in CASES), Band(lo=2)),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in FIXTURE_READS])
def test_fixture(read, value):
    assert read() == value


def failed(analysed):
    """Each script's exit and the end of its stderr, for a failing row."""
    return "\n".join(f"{name} exited {run.returncode}:\n{run.stderr[-2000:]}" for name, run in zip(("analyze.py", "charts.py"), analysed[1:]))


# id, the read of the two runs, its value
READS = [
    ("analyze-exits-0", lambda a: a[1].returncode, 0),
    ("charts-exits-0", lambda a: a[2].returncode, 0),
    ("analyze-reports-a-case-count", lambda a: len([line for line in a[1].stdout.splitlines() if "cases=" in line]), 1),
    *((f"{chart}-is-a-real-chart", lambda a, chart=chart: (a[0] / chart).stat().st_size, Band(lo=5000))
      for chart in ("throughput.png", "latency.png", "stability.png")),
]


@pytest.mark.process
@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in READS])
def test_run(analysed, read, value):
    assert read(analysed) == value, failed(analysed)


@pytest.mark.process
@pytest.mark.parametrize("name, written", [("summary.md", "summary.md"), ("chart_summary.md", "results/chart/adhoc/summary.md")])
def test_summary_golden(analysed, golden, name, written):
    golden(name, (analysed[0] / written).read_text())
