import os

import pytest

from cryptobench.shared.catalogue import groups as group_catalog_file
from cryptobench.shared.catalogue.interchange import Interchange
from testkit.flows.perf_repair.flow import Flow
from perfrepair.config import current, device_results, dotenv, load
from testkit.flows.perf_repair.gate import gate_device
from testkit.flows.perf_repair.names import HMAC, SHA
from testkit.fakes.pipeline import copied
from testkit.flows.perf_repair.recorded import recorded_run
from testkit.flows.perf_repair.stage import stage_setup
from testkit.flows.perf_repair.targets import target, Targets
from perfrepair.failure import last_failure
from perfrepair.catalog import signature
from cryptobench.shared.errors import policy


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    """No test reads the developer's .env, perfrepair.yaml or PERFREPAIR_* / ANTHROPIC_* credentials."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        empty = tmp_path_factory.mktemp("no-settings")
        # every test's folder is a temporary one; test_device_results.py checks the warning itself
        monkeypatch.setattr(device_results, "_warn_if_temp", lambda _folder: None)
        monkeypatch.setattr(dotenv, "ENV_FILE", empty / ".env")
        monkeypatch.setattr(load, "DEFAULT_FILE", empty / "perfrepair.yaml")
        for key in [k for k in os.environ if k.startswith("PERFREPAIR_")] + ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"]:
            monkeypatch.delenv(key, raising=False)
        yield


@pytest.fixture(autouse=True)
def no_real_model():
    """A test reaches no model: `claude` looked up on PATH is refused; a fake binary a test names by path still runs."""
    with pytest.MonkeyPatch.context() as monkeypatch:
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
        yield


@pytest.fixture(autouse=True)
def fake_benchmark_root(fake_pipeline):
    """The guide reads --identify before its apps; no test reaches the real pipeline, which starts Gradle."""
    fake_pipeline()


@pytest.fixture(autouse=True)
def detached_log(isolated_logging):
    """A command's attach() lasts for its process; each test starts without its handlers, level or stops reader."""
    isolated_logging("perfrepair")
    yield
    policy.reset()
    current.reset()
    last_failure()


@pytest.fixture
def flow(tmp_path, capsys, monkeypatch):
    """The guide across runs on the fake pipeline; @pytest.mark.fake_pipeline(**knobs) sets the pipeline's knobs."""
    return Flow(tmp_path, capsys, monkeypatch)


@pytest.fixture
def run(tmp_path):
    """The recorded run, inbound, built and grouped: the device folder the app steps read."""
    return recorded_run(tmp_path)


@pytest.fixture
def device(tmp_path, fake_pipeline):
    """The recorded benchmark as a stored folder, its config beside it, the fake pipeline measuring its deltas."""
    return gate_device(tmp_path, fake_pipeline)


@pytest.fixture
def base(run, tmp_path_factory):
    """The guide over apps.targets on the recorded run."""
    return Targets(run, tmp_path_factory.mktemp("targets"))


@pytest.fixture
def scoped(flow):
    """The flow filtered by apps, with two targets: one calling SHA-256, one HmacSHA256."""
    flow.filter = True
    flow.sha, flow.hmac = target(flow, "sha", SHA), target(flow, "hmac", HMAC)
    return flow


@pytest.fixture
def setup(tmp_path):
    """A results root and its global.yaml for the device stage."""
    return stage_setup(tmp_path)


@pytest.fixture
def bench_root(tmp_path, fake_pipeline):
    """A copy of the fake runner root answering as an outbound run with no --identify, its device fake-device."""
    fake_pipeline(bare=True, device_id="fake-device")
    return copied(tmp_path / "bench")


@pytest.fixture
def logger(isolated_logging):
    """The perfrepair logger with no handler but the tty's, for a test that attaches its own."""
    return isolated_logging("perfrepair", clear=True)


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
