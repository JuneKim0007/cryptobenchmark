"""A failed analysis script is its own charts_failed line, the others still run, and the run keeps the files it measured."""
from cryptobench.shared.log import problems as run_problems
from cryptobench.stages.analysis import scripts


def test_a_failed_chart_script_is_a_warning_and_analysis_goes_on(tmp_path, monkeypatch, capsys):
    tools = tmp_path / "apps/benchmark-runner/analysis"
    tools.mkdir(parents=True)
    (tools / "analyze.py").write_text("import no_such_module_at_all\n")
    (tools / "charts.py").write_text("raise SystemExit('never reached')\n")
    monkeypatch.setattr(scripts.paths, "repo", lambda: scripts.paths.Repo(tmp_path))
    files = {}
    scripts.analyse(tmp_path, files, tmp_path / "effective.yaml", tmp_path / "preparation", tmp_path / "benchmark", [], 1)
    out = capsys.readouterr().out
    assert out.count("charts_failed") == 4 and "charts.py: never reached" in out
    assert files["benchmark"] == tmp_path / "benchmark/benchmark.json"


def test_each_failed_script_reaches_the_run_s_problems(tmp_path, monkeypatch):
    tools = tmp_path / "apps/benchmark-runner/analysis"
    tools.mkdir(parents=True)
    for name in ("analyze.py", "run_counts.py", "credibility.py"):
        (tools / name).write_text("pass\n")
    (tools / "charts.py").write_text("raise SystemExit('no chart')\n")
    monkeypatch.setattr(scripts.paths, "repo", lambda: scripts.paths.Repo(tmp_path))
    problems = []
    with run_problems.kept_in(problems):
        scripts.analyse(tmp_path, {}, tmp_path / "effective.yaml", tmp_path / "preparation", tmp_path / "benchmark", [], 1)
    assert problems == ["charts_failed: analysis/charts.py: no chart"]
