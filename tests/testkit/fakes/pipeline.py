"""The one fake runner root: apps/benchmark-runner/pipeline.py and dependencies.py, every behaviour a FAKE_* knob (pipeline.py's docstring)."""
import shutil
from pathlib import Path

ROOT = Path(__file__).parent / "pipeline_root"
PIPELINE = ROOT / "apps/benchmark-runner/pipeline.py"


def use(monkeypatch, **knobs) -> Path:
    """CRYPTOBENCH_ROOT is the fake root; each knob sets FAKE_<KNOB> (True as 1, None unset) for every child after it."""
    monkeypatch.setenv("CRYPTOBENCH_ROOT", str(ROOT))
    for knob, value in knobs.items():
        name = f"FAKE_{knob.upper()}"
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, "1" if value is True else str(value))
    return ROOT


def copied(into: Path) -> Path:
    """A writable copy of the fake root, for a test that replaces its pipeline.py."""
    shutil.copytree(ROOT, into, ignore=shutil.ignore_patterns("__pycache__"))
    return into
