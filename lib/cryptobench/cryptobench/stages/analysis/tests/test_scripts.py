"""A failed analysis script is its own charts_failed line, the others still run, and the run keeps the files it measured."""
import pytest

from cryptobench.shared.log import problems as run_problems
from cryptobench.stages.analysis import scripts


@pytest.mark.parametrize("written, said, problems", [
    ({"analyze.py": "import no_such_module_at_all\n", "charts.py": "raise SystemExit('never reached')\n"}, (4, True), None),
    ({"analyze.py": "pass\n", "run_counts.py": "pass\n", "credibility.py": "pass\n", "charts.py": "raise SystemExit('no chart')\n"}, (1, False),
     ["charts_failed: analysis/charts.py: no chart"]),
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
    assert (out.count("charts_failed"), "charts.py: never reached" in out) == said
    assert problems is None or found == problems
    assert files["benchmark"] == tmp_path / "benchmark/benchmark.json"
