import argparse
from dataclasses import fields

import pytest

from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.log.crypto_log import coded_parts

from perfrepair.ai.runtime.gateway.args import add_agent_args
from perfrepair.ai.runtime.gateway.claude import ClaudeSettings
from perfrepair.config import load as load_module
from perfrepair.ai.__main__ import main as ai_main
from perfrepair.config.args import fill, load_settings, positive_int
from perfrepair.config.load import config_file, load
from perfrepair.config.settings import ConfigError
from cryptobench.shared.errors.input_error import InputError
from perfrepair.grouping.__main__ import main as grouping_main
from perfrepair.inputs.check import check_any, check_text
from perfrepair.inputs.table import (AI_GATEWAY_KEY, AI_GATEWAY_USE, APPS_REPLACE, GROUPING_ASSIGN, GROUPING_LIMIT,
                                     GROUPING_SESSIONS, GROUPING_TURNS)


def write(path, text):
    path.write_text(text)
    return path


def claude_values(loaded, role, **cli):
    block = loaded.settings.blocks.get("claude", {})
    return {f.name: loaded.role_value(role, f.name, AI_GATEWAY_KEY, cli.get(f.name), (block.get(f.name), "aiGateway.claude"),
                                      f.default, check_any) for f in fields(ClaudeSettings)}


def gateway_name(loaded, role, cli, default):
    use = loaded.settings.get(AI_GATEWAY_USE.key)
    return loaded.role_value(role, "gateway", AI_GATEWAY_USE, cli, (use, AI_GATEWAY_USE.key), default, check_text)


def under(tmp, value):
    return None if value is None else str(value).replace(str(tmp.resolve()), "{tmp}").replace(str(tmp), "{tmp}")


# id, the --perfrepair-config flag, PERFREPAIR_CONFIG (names under tmp; ~ is tmp), whether the package's perfrepair.yaml exists -> the
# file read or the refusal, {tmp} for the folder
@pytest.mark.parametrize("flag, env, packaged, read", [
    pytest.param("flag.yaml", "env.yaml", True, "{tmp}/flag.yaml", id="the-flag-first"),
    pytest.param(None, "env.yaml", True, "{tmp}/env.yaml", id="then-the-environment"),
    pytest.param(None, None, True, "{tmp}/perfrepair.yaml", id="then-the-package-file"),
    pytest.param(None, None, False, None, id="else-none"),
    pytest.param(None, "~/env.yaml", False, "{tmp}/env.yaml", id="a-named-file-expands-the-home-folder"),
    pytest.param("nope.yaml", None, True, "missing_file: {tmp}/nope.yaml (--perfrepair-config)", id="a-missing-flag-file-is-an-error"),
    pytest.param(None, "nope.yaml", True, "missing_file: {tmp}/nope.yaml (PERFREPAIR_CONFIG)", id="a-missing-environment-file-is-an-error"),
])
def test_config_file(tmp_path, monkeypatch, flag, env, packaged, read):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("flag.yaml", "env.yaml", *(("perfrepair.yaml",) if packaged else ())):
        write(tmp_path / name, "{}")
    monkeypatch.setattr(load_module, "DEFAULT_FILE", tmp_path / "perfrepair.yaml")
    environ = {"PERFREPAIR_CONFIG": env if env.startswith("~") else str(tmp_path / env)} if env else {}
    try:
        found = config_file(flag and tmp_path / flag, environ)
    except InputError as e:
        found = e
    assert under(tmp_path, found) == read


def test_loading_a_missing_named_file_is_one_coded_line(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path / "nope.yaml", {}, {})
    assert str(e.value) == f"missing_file: {tmp_path / 'nope.yaml'} (--perfrepair-config)"


def test_file_errors_name_the_file(tmp_path):
    bad = write(tmp_path / "c.yaml", "aiGateway: 3\n")
    with pytest.raises(ConfigError, match=r"^invalid: aiGateway 3, .*c.yaml\)$"):
        load(bad, {}, {})
    with pytest.raises(ConfigError, match=r"^unreadable_yaml: .*y.yaml: .* at line \d+ column \d+\s*\Z") as e:
        load(write(tmp_path / "y.yaml", "agent: [\n"), {}, {})
    assert "\n" not in str(e.value)


def test_agent_precedence_is_cli_env_block_dotenv_default_with_sources(tmp_path):
    f = write(tmp_path / "c.yaml", "aiGateway: {use: claude, claude: {model: file-model, effort: low}}\n")
    loaded = load(f, {"PERFREPAIR_MODEL": "env-model"}, {"PERFREPAIR_MODEL": "dot", "PERFREPAIR_EFFORT": "max",
                                                         "PERFREPAIR_AGENT": "dry-run"})
    assert gateway_name(loaded, APPS_REPLACE, "dry-run", "x") == "dry-run"
    assert claude_values(loaded, APPS_REPLACE) == {"auth": "subscription", "model": "env-model", "effort": "low", "binary": "claude", "webSearch": False}
    assert loaded.sources == {"apps.replace.gateway": "cli", "apps.replace.auth": "default", "apps.replace.binary": "default", "apps.replace.webSearch": "default",
                              "apps.replace.model": "env PERFREPAIR_MODEL", "apps.replace.effort": f"file {f} aiGateway.claude"}
    no_file = load(None, {}, {"PERFREPAIR_EFFORT": "max", "PERFREPAIR_AGENT": "dry-run"})
    assert claude_values(no_file, APPS_REPLACE)["effort"] == "max" and no_file.sources["apps.replace.effort"] == ".env PERFREPAIR_EFFORT"
    assert gateway_name(no_file, APPS_REPLACE, None, "x") == "dry-run"
    assert gateway_name(load(f, {}, {"PERFREPAIR_AGENT": "dry-run"}), APPS_REPLACE, None, "x") == "claude"


def test_a_role_key_beats_the_block_from_every_layer_and_other_keys_fall_back(tmp_path):
    f = write(tmp_path / "c.yaml", "aiGateway: {claude: {model: shared, binary: /opt/claude}}\n"
                                   "device: {grouping: {assign: {effort: xhigh, gateway: dry-run}}}\napps: {replace: {model: guide-model}}\n")
    loaded = load(f, {"PERFREPAIR_EFFORT": "low", "PERFREPAIR_AGENT": "claude"}, {})
    assert claude_values(loaded, GROUPING_ASSIGN) == {"auth": "subscription", "model": "shared", "effort": "xhigh", "binary": "/opt/claude", "webSearch": False}
    assert gateway_name(loaded, GROUPING_ASSIGN, None, "x") == "dry-run"
    assert loaded.sources["device.grouping.assign.effort"] == f"file {f} device.grouping.assign"
    assert claude_values(loaded, APPS_REPLACE)["model"] == "guide-model"
    assert claude_values(loaded, GROUPING_ASSIGN, effort="medium")["effort"] == "medium"


def test_a_role_section_never_supplies_a_gateway_only_key(tmp_path):
    loaded = load(write(tmp_path / "c.yaml", "apps: {replace: {auth: api}}\n"), {}, {})
    assert claude_values(loaded, APPS_REPLACE)["auth"] == "subscription"


@pytest.mark.parametrize("environ, dot, text, source", [
    ({"PERFREPAIR_EFFORT": "max"}, {}, "", "env PERFREPAIR_EFFORT"),
    ({}, {}, "aiGateway: {claude: {effort: max}}\n", "aiGateway.claude"),
    ({}, {"PERFREPAIR_EFFORT": "max"}, "", ".env PERFREPAIR_EFFORT")])
def test_every_gateway_wide_layer_raises_every_role_including_assign(tmp_path, environ, dot, text, source):
    loaded = load(write(tmp_path / "c.yaml", text), environ, dot)
    assert claude_values(loaded, GROUPING_ASSIGN)["effort"] == claude_values(loaded, APPS_REPLACE)["effort"] == "max"
    assert loaded.sources["device.grouping.assign.effort"].endswith(source)


@pytest.mark.parametrize("flag", (["--agent", "dry-run"], ["--auth", "api"], ["--model", "m"], ["--effort", "low"], ["--prompts", "p"]))
def test_build_refuses_a_model_flag_when_it_calls_no_model(tmp_path, capsys, flag):
    with pytest.raises(SystemExit) as e:
        grouping_main(["build", "--device-results", str(tmp_path), *flag])
    assert e.value.code == 2 and flag[0] in capsys.readouterr().err


@pytest.mark.parametrize("step", (["build"], ["interop-plan"], ["interop-read", "--results", "r"]))
def test_every_grouping_step_takes_the_device_from_the_results_root(tmp_path, capsys, step):
    with pytest.raises(SystemExit) as e:
        grouping_main(step)
    assert e.value.code == 2 and "--device-results (or --results-root)" in capsys.readouterr().err
    (tmp_path / "there" / "only-device").mkdir(parents=True)
    write(tmp_path / "there" / "only-device" / "manifest.yaml", "schemaVersion: 1\n")
    code = grouping_main([*step, "--results-root", str(tmp_path / "there")])
    [line] = [line for line in capsys.readouterr().err.splitlines() if line.startswith("error: ")]
    assert code == exit_of(coded_parts(line.removeprefix("error: "))[0]) != 70


def test_fill_keeps_cli_values_then_file_then_code_default_and_records_the_source(tmp_path):
    f = write(tmp_path / "c.yaml", "device: {grouping: {turns: 5}}\n")
    loaded = load(f, {}, {})
    args = argparse.Namespace(turns=None, sessions=None, limit=7)
    fill(loaded, args, {"turns": GROUPING_TURNS, "sessions": GROUPING_SESSIONS, "limit": GROUPING_LIMIT})
    assert (args.turns, args.sessions, args.limit) == (5, 2, 7)
    assert loaded.sources == {"device.grouping.turns": f"file {f}", "device.grouping.sessions": "default",
                              "device.grouping.limit": "cli"}


def test_a_bad_file_exits_2_with_the_error_line(tmp_path, capsys):
    ap = argparse.ArgumentParser()
    add_agent_args(ap, role=APPS_REPLACE)
    args = ap.parse_args(["--perfrepair-config", str(write(tmp_path / "c.yaml", "aiGateway: {claude: {token: x}}\n"))])
    with pytest.raises(SystemExit) as e:
        load_settings(ap, args)
    assert e.value.code == 2 and "secret_key: aiGateway.claude.token" in capsys.readouterr().err


@pytest.mark.parametrize("command", ((grouping_main, ["assign", "--device-results", "r"]),
                                     (ai_main, ["upgrade", "--device-results", "r", "--app", "x"])))
@pytest.mark.parametrize("flag", ("--turns", "--sessions", "--limit"))
@pytest.mark.parametrize("value", ("0", "x"))
def test_a_count_flag_takes_only_a_positive_integer(command, flag, value):
    main, arguments = command
    with pytest.raises(SystemExit) as e:
        main([*arguments, f"{flag}={value}"])
    assert e.value.code == 2 and positive_int("3") == 3
