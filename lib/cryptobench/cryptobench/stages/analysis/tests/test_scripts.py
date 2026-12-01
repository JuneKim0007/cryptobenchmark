"""A failed analysis script is its own charts_failed line, the others still run, and the run keeps the files it measured."""
import re

import pytest

from cryptobench.shared.log import problems as run_problems
from cryptobench.stages.analysis import scripts


@pytest.mark.process
# the charts_failed lines are exact; a script the folder lacks names the interpreter, matched as .+
@pytest.mark.parametrize("written, said, problems", [
    ({"analyze.py": "import no_such_module_at_all\n", "charts.py": "raise SystemExit('never reached')\n"}, [
        "notice: charts_failed: analysis/analyze.py: ModuleNotFoundError: No module named 'no_such_module_at_all'",
        *(f"notice: charts_failed: analysis/{name}: .+: can't open file '{{tmp}}/apps/benchmark-runner/analysis/{name}': "
          r"\[Errno 2\] No such file or directory" for name in ("run_counts.py", "credibility.py")),
        "notice: charts_failed: analysis/charts.py: never reached"], None),
    ({"analyze.py": "pass\n", "run_counts.py": "pass\n", "credibility.py": "pass\n", "charts.py": "raise SystemExit('no chart')\n"},
     ["notice: charts_failed: analysis/charts.py: no chart"], ["charts_failed: analysis/charts.py: no chart"]),
], ids=["each-failure-a-warning-and-analysis-goes-on", "only-the-failed-script-reaches-the-problems"])
def test_a_failed_script(tmp_path, monkeypatch, capsys, written, said, problems):
    tools = tmp_path / "apps/benchmark-runner/analysis"
    tools.mkdir(parents=True)
    for name, text in written.items():
        (tools / name).write_text(text)
    monkeypatch.setattr(scripts.paths, "repo", lambda: scripts.paths.Repo(tmp_path))
    files, found = {}, []
    with run_problems.kept_in(found):
        scripts.analyse(tmp_path, files, tmp_path / "effective.yaml", tmp_path / "preparation", tmp_path / "benchmark", [], 1)
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if "charts_failed" in line]
    assert len(lines) == len(said) and all(re.fullmatch(p.format(tmp=re.escape(str(tmp_path))) if "{tmp}" in p else re.escape(p), line)
                                           for p, line in zip(said, lines)), lines
    assert problems is None or found == problems
    assert files["benchmark"] == tmp_path / "benchmark/benchmark.json"
