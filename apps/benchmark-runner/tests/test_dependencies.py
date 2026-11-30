import argparse
import ast
import os
import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

import dependencies
from cryptobench.stages.measurement.energy import install
from failure import reported

ROOT = pathlib.Path(__file__).resolve().parents[3]
SCANNED = ("apps/benchmark-runner", "apps/cli", "tools", "apps/perf-repair/src", "lib/cryptobench")
# import name to the name requirements.txt installs it under
INSTALLED_AS = {"yaml": "pyyaml", "tree_sitter": "tree-sitter", "tree_sitter_java": "tree-sitter-java",
                "tree_sitter_kotlin": "tree-sitter-kotlin"}
THIRD_PARTY = {"yaml", "matplotlib", "perfetto", "manafa", "anthropic", "tree_sitter", "tree_sitter_java", "tree_sitter_kotlin"}


def requirements():
    lines = [line.strip() for line in (ROOT / "requirements.txt").read_text().splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def installed():
    return {line.split("=")[0].split(">")[0].lower() for line in requirements()}


def tracked():
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", *SCANNED],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / name for name in out.split("\0") if name]


def imported_top_levels(path):
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_every_third_party_module_the_repo_imports_is_in_requirements():
    sources = [path for path in tracked() if path.suffix == ".py"]
    imported = set()
    for path in sources:
        if "/tests/" not in path.as_posix():
            imported |= imported_top_levels(path)
    # a module neither stdlib nor the repo's own would be missing from THIRD_PARTY, or from the file
    names = imported - set(sys.stdlib_module_names)
    own = {p.stem for p in sources} | {d.name for p in sources for d in p.relative_to(ROOT).parents}
    assert names - own - THIRD_PARTY == set()
    assert {INSTALLED_AS.get(m, m) for m in THIRD_PARTY} <= installed()


def test_the_scope_pins_are_the_ones_pyproject_names():
    pyproject = (ROOT / "apps/perf-repair/pyproject.toml").read_text()
    for pin in ("tree-sitter==", "tree-sitter-java==", "tree-sitter-kotlin=="):
        line = next(r for r in requirements() if r.startswith(pin))
        assert f'"{line}"' in pyproject


def options(**set_):
    defaults = {"probe": False, "identify": False, "interop": None, "harness": None, "bench": False, "device": False,
                "energy_python": sys.executable}
    return argparse.Namespace(**{**defaults, **set_})


@pytest.fixture
def config(tmp_path):
    def write(run):
        path = tmp_path / "global.yaml"
        path.write_text(yaml.safe_dump({"run": run}))
        return path
    return write


@pytest.fixture
def hidden(monkeypatch):
    """The module names find_spec answers None for; every other is present."""
    names = set()
    monkeypatch.setattr(dependencies.importlib.util, "find_spec", lambda module: None if module in names else object())
    return names


def test_a_bench_without_matplotlib_is_one_coded_line_and_exit_69(config, hidden, capsys):
    hidden.add("matplotlib")
    with pytest.raises(SystemExit) as stopped, reported():
        dependencies.check(options(bench=True), config({}))
    assert stopped.value.code == 69
    assert "missing_dependency: matplotlib" in capsys.readouterr().err


@pytest.mark.parametrize("asked", [{"probe": True}, {"identify": True}, {"interop": "plan.yaml", "bench": True}, {},
                                   {"device": True, "harness": "harness.yaml"}])
def test_a_run_with_no_analysis_does_not_need_matplotlib(config, hidden, asked):
    hidden.add("matplotlib")
    dependencies.check(options(**asked), config({}))


@pytest.fixture
def installs(monkeypatch):
    """The sources whose venv a check asked for; each answers /cache/<source>/bin/python."""
    asked = []
    monkeypatch.setattr(install, "installed", lambda name: asked.append(name) or f"/cache/{name}/bin/python")
    return asked


def test_perfetto_is_needed_only_when_a_device_run_captures_energy(config, hidden, installs):
    hidden.add("perfetto")
    dependencies.check(options(device=True), config({}))
    captured = config({"harness": {"energy": {"capture": "measured"}}})
    dependencies.check(options(bench=True), captured)
    assert installs == []
    dependencies.check(options(device=True), captured)
    assert installs == ["rails"]


def test_an_explicit_energy_python_without_the_module_is_never_replaced(config, hidden, installs, capsys):
    hidden.add("perfetto")
    with pytest.raises(SystemExit), reported():
        dependencies.check(options(device=True, energy_python="/opt/other/python"), config({"harness": {"energy": {"capture": "measured"}}}))
    assert "missing_dependency: perfetto in --energy-python /opt/other/python" in capsys.readouterr().err
    assert installs == []


def test_the_manafa_source_needs_manafa_not_perfetto(config, hidden):
    hidden.add("perfetto")
    dependencies.check(options(device=True), config({"harness": {"energy": {"capture": "measured", "source": "manafa"}}}))


def test_the_energy_module_is_looked_for_in_the_energy_python(config):
    captured = config({"harness": {"energy": {"capture": "measured"}}})
    with pytest.raises(SystemExit), reported():
        dependencies.check(options(device=True, energy_python=str(ROOT / "no-such-python")), captured)


def test_the_command_exits_with_the_line_before_a_second_passes(tmp_path):
    # -S hides site-packages, so PyYAML itself is the module missing
    done = subprocess.run([sys.executable, "-S", str(ROOT / "apps/benchmark-runner/dependencies.py"), "--bench"], capture_output=True, text=True,
                          timeout=5, env={"PYTHONPATH": ""}, check=False)
    assert done.returncode == 1
    assert "missing_dependency: yaml" in done.stderr


def test_a_missing_module_is_exactly_one_stderr_line_perf_repair_reads(config, hidden, capsys):
    hidden.add("matplotlib")
    with pytest.raises(SystemExit) as stopped, reported():
        dependencies.check(options(bench=True), config({}))
    assert stopped.value.code == 69
    assert capsys.readouterr() == ("", "error: missing_dependency: matplotlib; pip install -r requirements.txt\n")


ENERGY_RUNS = [("rails", "perfetto", {"harness": {"energy": {"capture": "measured"}}}),
               ("manafa", "manafa", {"harness": {"energy": {"capture": "measured", "source": "manafa"}}})]


@pytest.mark.parametrize("source, missing, run", ENERGY_RUNS)
def test_a_missing_energy_module_is_installed_into_the_sources_venv_and_the_run_uses_it(config, hidden, installs, source, missing, run):
    hidden.add(missing)
    asked = options(device=True)
    dependencies.check(asked, config(run))
    assert (installs, asked.energy_python) == ([source], f"/cache/{source}/bin/python")


@pytest.mark.parametrize("source, missing, run", ENERGY_RUNS)
def test_a_failed_energy_install_is_exactly_one_stderr_line(config, hidden, monkeypatch, capsys, source, missing, run):
    def failing(name):
        raise install.InstallFailed(f"energy_install_failed: {name}: no network")
    hidden.add(missing)
    monkeypatch.setattr(install, "installed", failing)
    with pytest.raises(SystemExit), reported():
        dependencies.check(options(device=True), config(run))
    assert capsys.readouterr() == ("", f"error: energy_install_failed: {source}: no network\n")


def test_the_command_without_pyyaml_prints_exactly_its_line():
    done = subprocess.run([sys.executable, "-S", str(ROOT / "apps/benchmark-runner/dependencies.py"), "--bench"], capture_output=True, text=True,
                          timeout=5, env={"PYTHONPATH": ""}, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (1, "", "error: missing_dependency: yaml; pip install -r requirements.txt\n")


def command(script, *flags, library, root=ROOT):
    env = {k: v for k, v in os.environ.items() if k not in ("CRYPTOBENCH_CODE_ROOT", "CRYPTOBENCH_SUPPRESS_ERRORS")}
    return subprocess.run([sys.executable, str(root / "apps/benchmark-runner" / script), *flags], capture_output=True, text=True,
                          timeout=60, env={**env, "PYTHONPATH": str(library)}, check=False)


@pytest.mark.parametrize("script, flags, unchanged", [
    ("dependencies.py", (), (0, "", "")),
    ("pipeline.py", ("--probe", "--bench"),
     (2, "", "error: usage: --probe, --identify: no measuring, so neither goes with --bench, --harness or --interop\n")),
])
def test_cryptobench_from_another_place_is_refused_and_this_checkouts_runs_as_before(tmp_path, script, flags, unchanged):
    library = ROOT / "lib/cryptobench"
    elsewhere, older = tmp_path / "elsewhere", tmp_path / "older"
    shutil.copytree(library / "cryptobench", elsewhere / "cryptobench", ignore=shutil.ignore_patterns("__pycache__"))
    (older / "cryptobench").mkdir(parents=True)
    (older / "cryptobench/__init__.py").write_text("")
    refused = "error: library_outside_checkout: cryptobench loads from {}, not from this checkout's {}; set PYTHONPATH to that folder or pip install -e it\n"
    done = command(script, *flags, library=elsewhere)
    assert (done.returncode, done.stdout, done.stderr) == (1, "", refused.format((elsewhere / "cryptobench").resolve(), library.resolve()))
    # with this checkout pip install -e'd, its finder supplies cryptobench.shared, so the line names the library's path instead
    for loaded in (older, ROOT / "lib"):
        done = command(script, *flags, library=loaded)
        assert (done.returncode, done.stdout) == (1, "") and done.stderr in {
            refused.format((loaded / "cryptobench").resolve(), label) for label in ("library (lib/cryptobench)", library.resolve())}
    done = command(script, *flags, library=library)
    assert (done.returncode, done.stdout, done.stderr) == unchanged
    variant = pathlib.Path(str(ROOT).swapcase())
    if variant.exists():
        for done in command(script, *flags, library=library, root=variant), command(script, *flags, library=variant / "lib/cryptobench"):
            assert (done.returncode, done.stdout, done.stderr) == unchanged


def test_a_launcher_inside_another_checkout_checks_the_checkout_dependencies_py_sits_in(tmp_path):
    (tmp_path / "algorithms").mkdir()
    (tmp_path / "apps/benchmark-runner").mkdir(parents=True)
    (tmp_path / "apps/benchmark-runner/pipeline.py").write_text("")
    launcher = tmp_path / "launch.py"
    launcher.write_text(f"import sys\nsys.path.insert(0, {str(ROOT / 'apps/benchmark-runner')!r})\nimport dependencies\n")
    env = {k: v for k, v in os.environ.items() if k not in ("CRYPTOBENCH_CODE_ROOT", "CRYPTOBENCH_SUPPRESS_ERRORS")}
    done = subprocess.run([sys.executable, str(launcher)], capture_output=True, text=True, timeout=60,
                          env={**env, "PYTHONPATH": str(ROOT / "lib/cryptobench")}, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
