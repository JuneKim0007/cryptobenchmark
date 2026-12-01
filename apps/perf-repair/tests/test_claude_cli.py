import gc
import json
import subprocess

import pytest
from helpers import task

from perfrepair.dto.prompt import CorrectionPrompt, SystemPrompt
from cryptobench.shared.errors.failures import AgentFailed
from perfrepair.ai.runtime.agent import AgentRefused
from perfrepair.ai.runtime.gateway.claude_cli import ClaudeCliConversations, ClaudeCliError


class FakeCli:
    def __init__(self, outputs):
        self.outputs, self.calls = list(outputs), []

    def __call__(self, command, stdin, cwd, env, timeout):
        self.calls.append((command, stdin, cwd, env))
        out = self.outputs.pop(0)
        return subprocess.CompletedProcess(command, 0, out if isinstance(out, str) else json.dumps(out), "")


def ok(session, structured):
    return {"type": "result", "subtype": "success", "is_error": False, "stop_reason": "end_turn", "session_id": session,
            "result": json.dumps(structured), "structured_output": structured, "total_cost_usd": 0.01,
            "usage": {"input_tokens": 2, "output_tokens": 9, "cache_read_input_tokens": 800, "cache_creation_input_tokens": 0}}


def test_a_conversation_is_one_isolated_session_resumed_turn_by_turn(tmp_path):
    cli = FakeCli([ok("s-1", {"a": 1}), ok("s-1", {"a": 2})])
    convo = ClaudeCliConversations(runner=cli, workdir=tmp_path).start(SystemPrompt("t", "SYS"), {"type": "object"})
    assert json.loads(convo.ask(task("first")).text) == {"a": 1}
    assert convo.ask(CorrectionPrompt("t", "second")).usage["costUsd"] == 0.01
    first, second = cli.calls[0][0], cli.calls[1][0]
    for flag in ("--setting-sources", "--strict-mcp-config", "--disable-slash-commands", "--tools"):
        assert flag in first
    assert first[first.index("--setting-sources") + 1] == "" and first[first.index("--tools") + 1] == ""
    assert "--resume" not in first and second[second.index("--resume") + 1] == "s-1"
    assert [c[1] for c in cli.calls] == ["first", "second"] and cli.calls[0][2] == tmp_path
    assert json.loads((tmp_path / ".no-mcp.json").read_text()) == {"mcpServers": {}}


def test_a_new_conversation_never_resumes_another(tmp_path):
    cli = FakeCli([ok("s-1", {}), ok("s-2", {})])
    convos = ClaudeCliConversations(runner=cli, workdir=tmp_path)
    convos.start(SystemPrompt("t", "SYS"), {}).ask(task("x"))
    convos.start(SystemPrompt("t", "SYS"), {}).ask(task("y"))
    assert all("--resume" not in c[0] for c in cli.calls)


def failed_with(*outputs, code=0, stderr=""):
    """A runner whose call n answers outputs[n] (json for a dict) with this exit and stderr."""
    left = list(outputs)
    return lambda c, *_: subprocess.CompletedProcess(c, code, (lambda o: o if isinstance(o, str) else json.dumps(o))(left.pop(0)), stderr)


LIMIT = {**ok("s", {}), "structured_output": None, "result": "usage limit reached", "usage": {"input_tokens": 0, "output_tokens": 0}}


# id, the runner -> the failure's type and its line
@pytest.mark.parametrize("runner, failure", [
    pytest.param(failed_with({**ok("s", {}), "stop_reason": "refusal", "result": "declined"}), (AgentRefused, "declined"), id="a-refusal"),
    pytest.param(failed_with("not json"), (ClaudeCliError, "claude_cli_failed: claude -p exited 0: not json"), id="output-that-is-not-json"),
    pytest.param(failed_with({**ok("s", {}), "is_error": True, "subtype": "error_max_budget_usd"}), (ClaudeCliError, "claude_cli_failed: claude -p: error_max_budget_usd: {}"), id="an-error-result"),
    pytest.param(failed_with(LIMIT), (ClaudeCliError, "claude_cli_failed: claude -p: no model output: usage limit reached"), id="a-limit-notice-is-a-failure-never-an-answer-to-reject"),
    pytest.param(failed_with(ok("s", {}), code=1), (ClaudeCliError, "claude_cli_failed: claude -p: success: {}"), id="a-nonzero-exit-with-json-on-stdout"),
    pytest.param(failed_with("", code=1, stderr="line one\nline two\n"), (ClaudeCliError, "claude_cli_failed: claude -p exited 1: line one line two"), id="a-multi-line-failure-is-one-coded-line"),
    pytest.param(failed_with("", code=1), (ClaudeCliError, "claude_cli_failed: claude -p exited 1: no output"), id="a-failure-with-no-output-says-so"),
])
def test_failure(tmp_path, runner, failure):
    with pytest.raises(Exception) as e:
        ClaudeCliConversations(runner=runner, workdir=tmp_path).start(SystemPrompt("t", "S"), {}).ask(task("x"))
    assert (type(e.value), str(e.value)) == failure


def test_system_text_is_a_flag_and_the_message_goes_on_stdin(tmp_path):
    cli = FakeCli([ok("s-1", {})])
    ClaudeCliConversations(runner=cli, workdir=tmp_path).start(SystemPrompt("t", "SYS"), {}).ask(task("MSG"))
    command, stdin, _, _ = cli.calls[0]
    assert command[command.index("--system-prompt") + 1] == "SYS" and stdin == "MSG"


def test_lifetime_misuse_never_reaches_the_cli(tmp_path):
    cli = FakeCli([])
    convo = ClaudeCliConversations(runner=cli, workdir=tmp_path).start(SystemPrompt("t", "S"), {})
    with pytest.raises(TypeError, match="lifetime_mismatch"):
        convo.ask(CorrectionPrompt("t", "x"))
    assert cli.calls == []


def test_the_child_never_sees_the_credentials_and_runs_the_configured_binary(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-test")
    monkeypatch.setenv("KEEP_ME", "1")
    cli = FakeCli([ok("s-1", {})])
    convos = ClaudeCliConversations(binary="/opt/claude", runner=cli, workdir=tmp_path)
    convos.start(SystemPrompt("t", "S"), {}).ask(task("x"))
    command, _, _, env = cli.calls[0]
    assert command[0] == "/opt/claude" and env["KEEP_ME"] == "1"
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env


def test_a_hung_cli_is_killed_at_its_timeout_as_one_coded_failure(tmp_path):
    hung = tmp_path / "claude"
    hung.write_text("#!/bin/sh\nsleep 60\n")
    hung.chmod(0o755)
    convos = ClaudeCliConversations(binary=str(hung), workdir=tmp_path, timeout=1)
    with pytest.raises(AgentFailed) as e:
        convos.start(SystemPrompt("t", "S"), {}).ask(task("x"))
    assert e.value.code == "claude_cli_timeout" and "ran past 1s (timeouts.claude)" in str(e.value)


def test_a_client_removes_the_folder_it_made_and_keeps_one_it_was_given(tmp_path):
    client = ClaudeCliConversations()
    made = client.workdir
    assert made.is_dir()
    del client
    gc.collect()
    assert not made.exists()
    given = ClaudeCliConversations(workdir=tmp_path).workdir
    gc.collect()
    assert given.is_dir()
