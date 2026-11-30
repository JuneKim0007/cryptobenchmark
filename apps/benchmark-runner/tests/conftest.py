import pytest


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path_factory, monkeypatch):
    """The phone locks a run takes land in a temporary user cache, never the developer's."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))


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
def host_disk_fixed(monkeypatch):
    """The host's free space is the machine's; a fixed one keeps manifests and lines equal on every machine."""
    from cryptobench.shared.device import state
    monkeypatch.setattr(state, "host_free", lambda _root: 100.0)
