import logging
import os
from pathlib import Path

import pytest

from cryptobench.shared.catalogue import groups as group_catalog_file
from cryptobench.shared.catalogue.interchange import Interchange
from perfrepair.config import current, device_results, dotenv, load
from perfrepair.failure import last_failure
from perfrepair.catalog import signature
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.errors import policy


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory, monkeypatch):
    """No test reads the developer's .env, perfrepair.yaml or PERFREPAIR_* / ANTHROPIC_* credentials."""
    empty = tmp_path_factory.mktemp("no-settings")
    # every test's folder is a temporary one; test_device_results.py checks the warning itself
    monkeypatch.setattr(device_results, "_warn_if_temp", lambda _folder: None)
    monkeypatch.setattr(dotenv, "ENV_FILE", empty / ".env")
    monkeypatch.setattr(load, "DEFAULT_FILE", empty / "perfrepair.yaml")
    for key in [k for k in os.environ if k.startswith("PERFREPAIR_")] + ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    """A test reaches no model: `claude` looked up on PATH is refused; a fake binary a test names by path still runs."""
    from perfrepair.ai.runtime.gateway import claude_cli

    real = claude_cli._run

    def guarded(command, *args, **kwargs):
        if command[0] == "claude":
            raise AssertionError("a test reached the real claude CLI: pass a scripted conversation or --agent dry-run")
        return real(command, *args, **kwargs)
    monkeypatch.setattr(claude_cli, "_run", guarded)
    defaults = claude_cli.ClaudeCliConversations.__init__.__defaults__
    monkeypatch.setattr(claude_cli.ClaudeCliConversations.__init__, "__defaults__",
                        tuple(guarded if d is real else d for d in defaults))


@pytest.fixture(autouse=True)
def fake_benchmark_root(monkeypatch):
    """The guide reads --identify before its apps; no test reaches the real pipeline, which starts Gradle."""
    monkeypatch.setenv("CRYPTOBENCH_ROOT", str(Path(__file__).parent / "fixtures" / "guide"))


@pytest.fixture(autouse=True)
def detached_log():
    """A command's attach() lasts for its process; each test starts without its handlers, level or stops reader."""
    loggers = [logging.getLogger("perfrepair"), logging.getLogger("cryptobench.event")]
    kept = [(list(logger.handlers), logger.level) for logger in loggers]
    yield
    policy.reset()
    current.reset()
    last_failure()
    log_attach.SINK.close()
    for logger, (handlers, level) in zip(loggers, kept):
        logger.handlers[:] = handlers
        logger.setLevel(level)


@pytest.fixture
def no_group_catalog(monkeypatch):
    """A group catalog with no family, so a fixture's names are all unidentified."""
    monkeypatch.setattr(group_catalog_file, "load", lambda path: group_catalog_file.GroupCatalog("test", ()))
    group_catalog_file.group_catalog.cache_clear()
    yield
    group_catalog_file.group_catalog.cache_clear()


@pytest.fixture
def asked_by_model(monkeypatch, no_group_catalog):
    """No interchange rule and no catalog, so every item not screened out is asked: for tests of asking, whatever the fixture's names."""
    monkeypatch.setattr(signature, "interchange", lambda: Interchange({}, frozenset()))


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
def user_home(tmp_path_factory, monkeypatch):
    """A failed command's early log goes under the user's home: a test's goes under a temporary one."""
    home = tmp_path_factory.mktemp("home")
    # matplotlib's font cache stays the real home's, or each test rebuilds it
    monkeypatch.setenv("MPLCONFIGDIR", os.environ.get("MPLCONFIGDIR") or str(Path.home() / ".matplotlib"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
