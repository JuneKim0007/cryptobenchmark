"""The test kit's fixtures, loaded by the root conftest.py for every suite. The autouse ones isolate a test from the developer's machine."""
import os
from pathlib import Path

import pytest

from testkit.golden import check as _golden_check
from testkit.logs import isolate

NOGRADLE = Path(__file__).parent / "nogradle"


@pytest.fixture(autouse=True)
def nogradle_children(request):
    """Every child a test starts imports the guard first, so it cannot start Gradle; a `gradle`-marked test's children can."""
    with pytest.MonkeyPatch.context() as patch:
        if request.node.get_closest_marker("gradle") is None:
            patch.setenv("PYTHONPATH", os.pathsep.join(p for p in (str(NOGRADLE), os.environ.get("PYTHONPATH")) if p))
        yield


@pytest.fixture(autouse=True)
def user_home(tmp_path_factory, monkeypatch):
    """A failed run's early log goes under the user's home (~/Library/Logs, $XDG_STATE_HOME): a test's goes under a temporary one."""
    home = tmp_path_factory.mktemp("home")
    # matplotlib's font cache stays the real home's, or each test rebuilds it
    monkeypatch.setenv("MPLCONFIGDIR", os.environ.get("MPLCONFIGDIR") or str(Path.home() / ".matplotlib"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path_factory):
    """The phone locks and energy venvs land in a temporary user cache; a test's monkeypatch.undo() cannot drop it."""
    cache = tmp_path_factory.mktemp("cache")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_CACHE_HOME", str(cache))
        yield cache


@pytest.fixture(autouse=True)
def log_level_restored(monkeypatch):
    """A command's --log-level sets the tty and CRYPTOBENCH_LOG_LEVEL for the process; each test starts from neither."""
    from cryptobench.shared.log.flags import LEVEL_ENV
    from cryptobench.shared.log.tty import TTY
    monkeypatch.delenv(LEVEL_ENV, raising=False)
    level, stream = TTY.level, TTY.info_stream
    yield
    TTY.level, TTY.info_stream = level, stream


@pytest.fixture(autouse=True)
def host_disk(request, monkeypatch):
    """The host's free space, fixed so manifests and lines are equal on every machine; parametrize it indirectly for another value."""
    from cryptobench.shared.device import state
    value = getattr(request, "param", 100.0)
    monkeypatch.setattr(state, "host_free", lambda _root: value)
    return value


@pytest.fixture
def isolated_logging(monkeypatch):
    """isolated_logging(*names, clear=False): those loggers, the event logger and the tty saved and restored, the sink closed after."""
    with isolate(monkeypatch) as named:
        yield named


@pytest.fixture
def golden(request):
    """golden(name, actual): compared parsed against <test folder>/golden/<name>; UPDATE_GOLDEN=1 rewrites it."""
    return lambda name, actual, **options: _golden_check(Path(request.path).parent / "golden" / name, actual, **options)


@pytest.fixture
def fake_pipeline(monkeypatch):
    """fake_pipeline(**knobs): CRYPTOBENCH_ROOT is the one fake runner root and each knob its FAKE_<KNOB>; returns the root."""
    from testkit.fakes.pipeline import use
    return lambda **knobs: use(monkeypatch, **knobs)
