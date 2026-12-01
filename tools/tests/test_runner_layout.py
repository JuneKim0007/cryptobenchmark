"""apps/benchmark-runner holds the entry points and the scripts run by path; the code a run imports lives in lib/cryptobench, a stage with an
entry through its package."""
import ast
import pathlib

RUNNER = pathlib.Path(__file__).resolve().parents[2] / "apps/benchmark-runner"
# failure.py: the entry points' error line, imported before dependencies.py knows cryptobench imports
ENTRY_POINTS = {"pipeline.py", "dependencies.py", "explain.py", "failure.py"}
# energy/ runs under --energy-python, analysis/ as subprocesses by path
BY_PATH = {"energy", "analysis"}


def test_the_runner_holds_only_entry_points_and_scripts_run_by_path():
    found = {p.name for p in RUNNER.iterdir() if p.name not in ("__pycache__", "tests") and not p.name.startswith(".")}
    assert found <= ENTRY_POINTS | BY_PATH, f"move into lib/cryptobench: {sorted(found - ENTRY_POINTS - BY_PATH)}"


# stages with a public entry; measurement follows at c12
ENTRY_STAGES = ("configuration", "discovery", "verification", "analysis")
LIBRARY = RUNNER.parents[1] / "lib/cryptobench"


def _inside(module):
    """The stage module an import names below a stage's package, or None."""
    parts = module.split(".")
    return module if parts[:2] == ["cryptobench", "stages"] and len(parts) > 3 and parts[2] in ENTRY_STAGES else None


def _imported(node):
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom) and node.module:
        below = [f"{node.module}.{a.name}" for a in node.names
                 if (LIBRARY / node.module.replace(".", "/") / a.name).with_suffix(".py").is_file()
                 or (LIBRARY / node.module.replace(".", "/") / a.name).is_dir()]
        return [node.module, *below]
    return []


def test_the_runner_imports_a_stage_only_through_its_package():
    found = sorted(f"{path.relative_to(RUNNER)}:{node.lineno}: {module}" for path in sorted(RUNNER.rglob("*.py")) if "tests" not in path.parts
                   for node in ast.walk(ast.parse(path.read_text())) for module in _imported(node) if _inside(module))
    assert not found, "import the stage package, not its modules:\n" + "\n".join(found)
