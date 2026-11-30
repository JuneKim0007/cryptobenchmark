import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from helpers import SYSTEM, task
from testkit.flows.perf_repair.recorded import with_results

from perfrepair.ai.__main__ import main as ai
from perfrepair.ai.attempt.escalate import next_tier
from perfrepair.ai.parse.algorithm_classify import command as classify
from perfrepair.ai.parse.grouping_assign import command as assign
from cryptobench.shared import paths
from cryptobench.shared.errors.failures import AgentFailed
from perfrepair.ai.runtime.agent import ScriptedConversations
from perfrepair.ai.runtime.gateway import registry
from perfrepair.ai.runtime.gateway.args import add_agent_args
from perfrepair.ai.runtime.gateway.claude_api import ClaudeConversations
from perfrepair.ai.runtime.gateway.claude_cli import ClaudeCliConversations
from perfrepair.ai.runtime.gateway.contract import Gateway
from perfrepair.ai.runtime.gateway.spawn import spawn
from perfrepair.ai.select import command as select_command
from perfrepair.config import dotenv
from perfrepair.config.args import load_settings
from perfrepair.config.settings import ConfigError
from perfrepair.inputs.check import Invalid, check_one_of
from perfrepair.inputs.resolve import InputError
from perfrepair.inputs.table import APPS_REPLACE, GROUPING_ASSIGN, SCREENING_CLASSIFY
from perfrepair.data_handler.inbound.__main__ import main as inbound
from perfrepair.grouping.__main__ import main as grouping
from perfrepair.guide.command import main as guide

DRY = ScriptedConversations(lambda *_: {})
F = Path(__file__).parent / "fixtures" / "results" / "test-api36-00000000" / "manifest.yaml"
EXAMPLE = paths.repo().perfrepair_example


def spawned(tmp_path, text="", argv=(), role=GROUPING_ASSIGN):
    ap = argparse.ArgumentParser()
    add_agent_args(ap, role=role)
    config = tmp_path / "c.yaml"
    config.write_text(text)
    args = ap.parse_args(["--perfrepair-config", str(config), *argv])
    return spawn(args, load_settings(ap, args), DRY)


def error(tmp_path, text="", argv=(), role=GROUPING_ASSIGN):
    with pytest.raises(ValueError) as e:
        spawned(tmp_path, text, argv, role)
    assert "\n" not in str(e.value)
    return str(e.value)


def reads(convos, wanted):
    """What a row reads of a spawn: kind (the conversations' class, or DRY), <conversations|tier>.<attribute>."""
    got = {}
    for key in wanted:
        if key == "kind":
            got[key] = "DRY" if convos.conversations is DRY else type(convos.conversations).__name__
        else:
            owner, attribute = key.split(".")
            got[key] = getattr(getattr(convos, owner), attribute)
    return got


def environment(monkeypatch, tmp_path, env, dotenv_text):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    if dotenv_text is not None:
        (tmp_path / ".env").write_text(dotenv_text)
        monkeypatch.setattr(dotenv, "ENV_FILE", tmp_path / ".env")


OWN = "aiGateway: {use: claude}\ndevice: {grouping: {assign: {gateway: dry-run}}}\n"
CLI, API = "ClaudeCliConversations", "ClaudeConversations"

# id, perfrepair.yaml, flags, environment, .env (None: none), role, the module it needs -> what it reads (as reads takes it) and the warnings
SPAWNED = [
    ("the-flags-reach-the-gateway", "", ["--effort", "high", "--agent", "claude", "--model", "m"], {}, None, GROUPING_ASSIGN, None,
     {"kind": CLI, "conversations.effort": "high", "conversations.model": "m"}, []),
    ("a-role-can-take-its-own-gateway", OWN, [], {}, None, GROUPING_ASSIGN, None,
     {"kind": "DRY", "tier.gateway": "dry-run", "tier.model": None}, []),
    ("another-role-keeps-the-file-s-gateway", OWN, [], {}, None, APPS_REPLACE, None, {"kind": CLI}, []),
    ("dotenv-fills-the-gateway", "", [], {}, "PERFREPAIR_AGENT=dry-run\n", GROUPING_ASSIGN, None, {"kind": "DRY"}, []),
    ("dotenv-is-below-the-file", "aiGateway: {use: claude}\n", [], {}, "PERFREPAIR_AGENT=dry-run\n", GROUPING_ASSIGN, None, {"kind": CLI}, []),
    ("auth-api-with-its-secret-withholds-nothing-from-its-client", "", [], {"PERFREPAIR_AUTH": "api", "ANTHROPIC_API_KEY": "x"}, None,
     GROUPING_ASSIGN, "anthropic", {"kind": API}, []),
    ("a-dotenv-secret-is-enough", "", ["--auth", "api"], {}, "ANTHROPIC_API_KEY=x\n", GROUPING_ASSIGN, "anthropic", {"kind": API}, []),
    ("dry-run-ignores-the-keys-it-does-not-have", "", ["--agent", "dry-run", "--effort", "whatever", "--auth", "x", "--model", "m"], {}, None,
     GROUPING_ASSIGN, None, {"kind": "DRY"}, []),
    ("the-cli-gets-timeouts-claude", "aiGateway: {use: claude}\ntimeouts: {claude: 7}\n", [], {}, None, GROUPING_ASSIGN, None,
     {"conversations.timeout": 7}, []),
    *((f"a-bad-gateway-key-warns-once-and-spawns-{n}", text, [], env, None, GROUPING_ASSIGN, None, {"tier.effort": effort}, [warned])
      for n, (text, env, warned, effort) in enumerate((
          ("aiGateway: {claude: {effrt: low}}\n", {}, "unknown_key_ignored: aiGateway.claude.effrt, known ['auth', 'model', 'effort', 'binary', 'webSearch'] (file {config})", "low"),
          ("aiGateway: {dry-run: {model: m}}\n", {}, "unknown_key_ignored: aiGateway.dry-run.model, known [] (file {config})", "low"),
          ("aiGateway: {use: dry-run, claude: {effort: hgh}}\n", {}, "invalid_ignored: aiGateway.claude.effort hgh, one of ['low', 'medium', 'high', 'xhigh', 'max']; ignored (file {config})", None),
          ("aiGateway: {claude: {binary: 3}}\n", {}, "invalid_ignored: aiGateway.claude.binary 3, a non-empty string; ignored (file {config})", "low"),
          ("device: {grouping: {assign: {effort: hgh}}}\n", {}, "invalid_ignored: device.grouping.assign.effort hgh, one of ['low', 'medium', 'high', 'xhigh', 'max']; using the default low (file {config} device.grouping.assign)", "low"),
          ("", {"PERFREPAIR_EFFORT": "hgh"}, "invalid_ignored: device.grouping.assign.effort hgh, one of ['low', 'medium', 'high', 'xhigh', 'max']; using the default low (env PERFREPAIR_EFFORT)", "low")), 1)),
]


@pytest.mark.parametrize("text, argv, env, dotenv_text, role, needs, wanted, warnings", [pytest.param(*row[1:], id=row[0]) for row in SPAWNED])
def test_spawn(tmp_path, monkeypatch, caplog, text, argv, env, dotenv_text, role, needs, wanted, warnings):
    if needs:
        pytest.importorskip(needs)
    environment(monkeypatch, tmp_path, env, dotenv_text)
    convos = spawned(tmp_path, text, argv, role)
    assert (reads(convos, wanted), [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]) == (
        wanted, [w.format(config=tmp_path / "c.yaml") for w in warnings])


# id, perfrepair.yaml, flags, environment, the module it needs -> the refusal's type and line ({config} for the file)
REFUSED = [
    ("auth-api-in-the-file-needs-its-secret-before-any-work", "aiGateway: {claude: {auth: api}}\n", [], {}, "anthropic", ConfigError, "missing_secret: ANTHROPIC_API_KEY: gateway claude needs it in the environment or .env"),
    ("auth-api-as-a-flag-needs-its-secret", "", ["--auth", "api"], {}, "anthropic", ConfigError, "missing_secret: ANTHROPIC_API_KEY: gateway claude needs it in the environment or .env"),
    ("auth-api-from-the-environment-needs-its-secret", "", [], {"PERFREPAIR_AUTH": "api"}, "anthropic", ConfigError, "missing_secret: ANTHROPIC_API_KEY: gateway claude needs it in the environment or .env"),
    ("a-missing-sdk-is-one-coded-line", "", ["--auth", "api"], {"ANTHROPIC_API_KEY": "x"}, "-anthropic", AgentFailed, "claude_api_missing: auth api needs the anthropic package: pip install -e .[api]"),
    ("an-unknown-gateway-in-use", "aiGateway: {use: gemini}\n", [], {}, None, ConfigError, "unknown_gateway: gemini (file {config} aiGateway.use), known ['claude', 'dry-run']"),
    ("an-unknown-role-gateway", "device: {grouping: {assign: {gateway: gemini}}}\n", [], {}, None, ConfigError, "unknown_gateway: gemini (file {config} device.grouping.assign), known ['claude', 'dry-run']"),
    ("an-unknown-gateway-from-the-environment", "", [], {"PERFREPAIR_AGENT": "claude-code"}, None, ConfigError, "unknown_gateway: claude-code (env PERFREPAIR_AGENT), known ['claude', 'dry-run']"),
    ("an-unknown-gateway-block", "aiGateway: {gemini: {model: m}}\n", [], {}, None, ConfigError, "unknown_gateway: gemini (aiGateway.gemini), known ['claude', 'dry-run']"),
    ("a-bad-auth-in-the-file", "aiGateway: {use: dry-run, claude: {auth: oauth}}\n", [], {}, None, InputError, "invalid: aiGateway.claude.auth oauth, one of ['subscription', 'api'] (file {config})"),
    ("a-gateway-that-is-not-a-name", "aiGateway: {use: 3}\n", [], {}, None, InputError, "invalid: device.grouping.assign.gateway 3, a non-empty string (file {config} aiGateway.use)"),
    ("a-bad-auth-from-the-environment", "", [], {"PERFREPAIR_AUTH": "x"}, None, InputError, "invalid: device.grouping.assign.auth x, one of ['subscription', 'api'] (env PERFREPAIR_AUTH)"),
    ("a-bad-effort-flag-is-an-error-not-a-fallback", "", ["--effort", "hgh"], {}, None, InputError, "invalid: device.grouping.assign.effort hgh, one of ['low', 'medium', 'high', 'xhigh', 'max'] (cli)"),
    ("a-bad-auth-flag-is-an-error-not-a-fallback", "", ["--auth", "x"], {}, None, InputError, "invalid: device.grouping.assign.auth x, one of ['subscription', 'api'] (cli)"),
]


@pytest.mark.parametrize("text, argv, env, needs, kind, line", [pytest.param(*row[1:], id=row[0]) for row in REFUSED])
def test_spawn_refused(tmp_path, monkeypatch, text, argv, env, needs, kind, line):
    if needs == "-anthropic":
        monkeypatch.setitem(sys.modules, "anthropic", None)
    elif needs:
        pytest.importorskip(needs)
    environment(monkeypatch, tmp_path, env, None)
    with pytest.raises(Exception) as e:
        spawned(tmp_path, text, argv)
    assert (type(e.value), str(e.value)) == (kind, line.format(config=tmp_path / "c.yaml"))


@dataclass(frozen=True)
class FakeSettings:
    colour: str = "red"
    effort: str = "tiny"

    def __post_init__(self):
        check_one_of("colour", self.colour, ("red", "blue"))
        if self.effort not in ("tiny", "huge"):
            raise Invalid("effort", self.effort, "tiny or huge")


class FakeConversations(ScriptedConversations):
    def __init__(self, values):
        super().__init__(lambda *_: {"colour": values.colour})
        self.values = values


FAKE = Gateway("fake", FakeSettings, lambda values, _dry: FakeConversations(values), lambda _: "FAKE_SECRET")


def test_a_new_provider_is_one_registry_row_and_a_yaml_block(tmp_path, monkeypatch):
    monkeypatch.setitem(registry.GATEWAYS, "fake", FAKE)
    monkeypatch.setenv("FAKE_SECRET", "x")
    text = "aiGateway:\n  use: fake\n  fake: {colour: blue}\ndevice:\n  grouping:\n    assign: {effort: huge}\n"
    convos = spawned(tmp_path, text)
    assert convos.conversations.values == FakeSettings("blue", "huge")
    assert json.loads(convos.start(SYSTEM, {}).ask(task("x")).text) == {"colour": "blue"}
    assert (convos.tier.gateway, convos.tier.model, convos.tier.effort) == ("fake", None, "huge")
    assert spawned(tmp_path, "aiGateway: {use: fake, fake: {colour: green}}\n", role=APPS_REPLACE).conversations.values.colour == "red"
    assert spawned(tmp_path, "aiGateway: {use: claude, fake: {effort: bad}}\n").tier.gateway == "claude"
    monkeypatch.delenv("FAKE_SECRET")
    assert error(tmp_path, text).startswith("missing_secret: FAKE_SECRET: gateway fake")


def _help():
    ap = argparse.ArgumentParser()
    add_agent_args(ap, role=APPS_REPLACE)
    return ap.format_help()


@pytest.fixture
def run(tmp_path):
    run = tmp_path / "run"
    assert inbound(["--device-results", str(with_results(run))]) == 0
    assert grouping(["build", "--device-results", str(with_results(run))]) == 0
    return run


@pytest.mark.parametrize("command, argv", [
    (grouping, ["assign", "--device-results", "{run}"]),
    (ai, ["replace", "--device-results", "{run}", "--app", "x"]),
    (guide, ["--app", "{run}", "--device-results", "{run}"]),
])
def test_every_model_command_refuses_a_missing_secret_before_any_work(run, tmp_path, capsys, command, argv):
    before = sorted(p for p in run.rglob("*"))
    config = tmp_path / "c.yaml"
    config.write_text("aiGateway: {claude: {auth: api}}\n")
    capsys.readouterr()
    assert command([*[a.replace("{run}", str(run)) for a in argv], "--perfrepair-config", str(config)]) == 1
    err = [line for line in capsys.readouterr().err.splitlines() if not line.startswith("setting ")]
    assert len(err) == 1 and err[0].startswith("error: missing_secret: ANTHROPIC_API_KEY")
    assert sorted(p for p in run.rglob("*")) == before


def test_build_with_ai_review_refuses_before_any_work(tmp_path, capsys):
    run, config = tmp_path / "run", tmp_path / "c.yaml"
    assert inbound(["--device-results", str(with_results(run))]) == 0
    config.write_text("device: {screening: {aiReview: true}}\naiGateway: {use: nope}\n")
    capsys.readouterr()
    assert grouping(["build", "--device-results", str(with_results(run)), "--perfrepair-config", str(config)]) == 1
    assert capsys.readouterr().err.splitlines()[-1].startswith("error: unknown_gateway: nope ")
    assert not (run / "grouping").exists()


def test_each_command_gets_its_own_dry_run_stand_in_and_no_module_keeps_one():
    for module in (classify, assign, select_command):
        assert module.dry_run() is not module.dry_run()
        assert not any(isinstance(v, ScriptedConversations) for v in vars(module).values())


@pytest.mark.parametrize("role", [SCREENING_CLASSIFY, GROUPING_ASSIGN, APPS_REPLACE])
def test_web_search_is_off_by_default_for_every_role_and_every_tier_it_escalates_to(tmp_path, role):
    # from the weakest model, so the tier it escalates to is checked too
    s = spawned(tmp_path, "aiGateway: {use: claude}\n", ["--model", "claude-haiku-5-5"], role=role)
    tier, seen = s.tier, []
    while tier is not None:
        seen.append((tier.webSearch, s.at(tier).conversations.web_search))
        tier = next_tier(tier, s.ladder)
    assert len(seen) > 1 and set(seen) == {(False, False)}
    assert "webSearch: true" not in EXAMPLE.read_text()
