"""The test kit's fixtures, loaded by the root conftest.py for every suite. The autouse ones isolate a test from the developer's machine."""
import os
from pathlib import Path

import pytest

from testkit.golden import check as _golden_check
from testkit.logs import isolate
from testkit.nogradle import testkit_nogradle as guard

NOGRADLE = Path(guard.FOLDER)


def pytest_configure(config):
    guard.install()
    config.addinivalue_line("markers", "isolated_logging(*names, clear=False): the named loggers restored after the test (isolated_logging)")
    config.addinivalue_line("markers", "fake_pipeline(**knobs): the fake runner root's FAKE_* knobs for the test (fake_pipeline)")


def pytest_collection_modifyitems(items):
    unknobbed = [item.nodeid for item in items if item.get_closest_marker("fake_pipeline") and "fake_pipeline" not in item.fixturenames]
    if unknobbed:
        raise pytest.UsageError("the fake_pipeline marker sets knobs only through the fake_pipeline fixture, which these tests do not "
                                "use: " + ", ".join(unknobbed[:5]))


@pytest.fixture(autouse=True)
def nogradle(request):
    """No Gradle start in the test or any child it starts, the guard first on every child's PYTHONPATH; a `gradle`-marked test is free.
    Private patches: a test's monkeypatch.undo() cannot drop them."""
    allowed = request.node.get_closest_marker("gradle") is not None
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(guard, "active", not allowed)
        if not allowed:
            patch.setenv("PYTHONPATH", guard.guarded_env(None)["PYTHONPATH"])
        yield


@pytest.fixture(autouse=True)
def user_home(tmp_path_factory):
    """A failed run's early log goes under the user's home (~/Library/Logs, $XDG_STATE_HOME): a test's goes under a temporary one."""
    home = tmp_path_factory.mktemp("home")
    with pytest.MonkeyPatch.context() as patch:
        # matplotlib's font cache stays the real home's, or each test rebuilds it
        patch.setenv("MPLCONFIGDIR", os.environ.get("MPLCONFIGDIR") or str(Path.home() / ".matplotlib"))
        patch.setenv("HOME", str(home))
        patch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
        yield home


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path_factory):
    """The phone locks and energy venvs land in a temporary user cache; a test's monkeypatch.undo() cannot drop it."""
    cache = tmp_path_factory.mktemp("cache")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_CACHE_HOME", str(cache))
        yield cache


@pytest.fixture(autouse=True)
def log_level_restored():
    """A command's --log-level sets the tty and CRYPTOBENCH_LOG_LEVEL for the process; each test starts from neither."""
    from cryptobench.shared.log.flags import LEVEL_ENV
    from cryptobench.shared.log.tty import TTY
    level, stream = TTY.level, TTY.info_stream
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv(LEVEL_ENV, raising=False)
        yield
    TTY.level, TTY.info_stream = level, stream


@pytest.fixture(autouse=True)
def host_disk(request):
    """The host's free space, fixed so manifests and lines are equal on every machine; an indirect parameter gives another value,
    None the real reading."""
    from cryptobench.shared.device import state
    value = getattr(request, "param", 100.0)
    with pytest.MonkeyPatch.context() as patch:
        if value is not None:
            patch.setattr(state, "host_free", lambda _root: value)
        yield value


@pytest.fixture(autouse=True)
def logging_marked(request):
    """@pytest.mark.isolated_logging(*names, clear=False) on a test or module: isolated_logging(*names) for it."""
    marker = request.node.get_closest_marker("isolated_logging")
    if marker is None:
        yield None
        return
    with pytest.MonkeyPatch.context() as patch, isolate(patch) as named:
        yield named(*marker.args, **marker.kwargs)


@pytest.fixture
def isolated_logging():
    """isolated_logging(*names, clear=False): those loggers, the event logger and the tty saved and restored, the sink closed after."""
    with pytest.MonkeyPatch.context() as patch, isolate(patch) as named:
        yield named


@pytest.fixture
def golden(request):
    """golden(name, actual): compared parsed against <test folder>/golden/<name>; UPDATE_GOLDEN=1 rewrites it."""
    return lambda name, actual, **options: _golden_check(Path(request.path).parent / "golden" / name, actual, **options)


@pytest.fixture
def fake_pipeline(request):
    """fake_pipeline(**knobs): CRYPTOBENCH_ROOT is the one fake runner root and each knob its FAKE_<KNOB>; returns the root.
    @pytest.mark.fake_pipeline(**knobs) on a test or module sets them first. Its own patch: a test's monkeypatch.undo() keeps them."""
    from testkit.fakes.pipeline import use
    marker = request.node.get_closest_marker("fake_pipeline")
    with pytest.MonkeyPatch.context() as patch:
        if marker is not None:
            use(patch, **marker.kwargs)
        yield lambda **knobs: use(patch, **knobs)
