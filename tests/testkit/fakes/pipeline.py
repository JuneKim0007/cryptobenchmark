"""The one fake runner root: apps/benchmark-runner/pipeline.py and dependencies.py, every behaviour a FAKE_* knob (pipeline.py's docstring)."""
import shutil
from pathlib import Path

ROOT = Path(__file__).parent / "pipeline_root"
PIPELINE = ROOT / "apps/benchmark-runner/pipeline.py"


def use(monkeypatch, root=ROOT, **knobs) -> Path:
    """CRYPTOBENCH_ROOT is root (the fake one unless a test names another); each knob sets FAKE_<KNOB> (True as 1, None unset) for
    every child after it."""
    monkeypatch.setenv("CRYPTOBENCH_ROOT", str(root))
    for knob, value in knobs.items():
        name = f"FAKE_{knob.upper()}"
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, "1" if value is True else str(value))
    return Path(root)


def copied(into: Path) -> Path:
    """A writable copy of the fake root: test_outbound.py's bench_root, a distinct root path, which test_deadline_kill.py imports and
    writes its own pipeline.py into. The copy finds no recorded results by its place: run it with FAKE_BARE or name them with
    FAKE_RECORDED."""
    shutil.copytree(ROOT, into, ignore=shutil.ignore_patterns("__pycache__"))
    return into
