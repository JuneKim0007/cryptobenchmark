from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import weakref
from pathlib import Path
from typing import Callable

from cryptobench.shared.process.deadline import Deadline
from cryptobench.shared.process.env import child_env
from ....dto.prompt import CorrectionPrompt, SystemPrompt, TaskPrompt
from ..agent.conversation import LifetimeGuarded
from cryptobench.shared.errors.failures import AgentFailed
from ..agent.reply import AgentRefused, AgentReply
from .claude_api import DEFAULT_MODEL

WEB_SEARCH = "WebSearch"
# claude -p keeps nothing a stop could save: a short grace, then the group is killed
GRACE_SECONDS = 10
Runner = Callable[[list[str], str, Path, dict[str, str], "int | None"], subprocess.CompletedProcess]


class ClaudeCliError(AgentFailed):
    """Not found, not logged in, overloaded, budget."""

    def __init__(self, detail: str):
        super().__init__("claude_cli_failed", detail)


def _run(command: list[str], stdin: str, cwd: Path, env: dict[str, str], timeout: int | None) -> subprocess.CompletedProcess:
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          cwd=cwd, env=env, start_new_session=True) as process, Deadline(process, timeout, GRACE_SECONDS) as deadline:
        out, err = process.communicate(stdin)
    if deadline.expired:
        raise subprocess.TimeoutExpired(command, timeout)
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def _raise_unless_answered(returncode: int, out: dict) -> None:
    if returncode != 0 or out.get("is_error") or out.get("subtype") != "success":
        raise ClaudeCliError(f"claude -p: {out.get('subtype')}: {str(out.get('result'))[:300]}")
    # no model wrote this (a limit notice): as an answer it would be rejected until the item is dropped
    if out.get("usage") and not out["usage"].get("output_tokens"):
        raise ClaudeCliError(f"claude -p: no model output: {str(out.get('result'))[:300]}")


def _answered(out: dict) -> str | None:
    """The model that wrote most of the reply, by the CLI's own usage per model."""
    usage = out.get("modelUsage") or {}
    return max(usage, key=lambda m: (usage[m] or {}).get("outputTokens", 0), default=None)


class ClaudeCliSession(LifetimeGuarded):

    def __init__(self, owner: "ClaudeCliConversations", system: SystemPrompt, schema: dict):
        super().__init__(system)
        self.owner, self.schema, self.session_id = owner, schema, None

    def _ran(self, command: list[str], text: str) -> subprocess.CompletedProcess:
        o = self.owner
        try:
            return o.runner(command, text, o.workdir, child_env(), o.timeout)
        except subprocess.TimeoutExpired:
            raise AgentFailed("claude_cli_timeout", f"{o.binary} -p ran past {o.timeout}s (timeouts.claude); stopped") from None
        except OSError as e:
            raise ClaudeCliError(f"cannot run {o.binary}: {e}") from e

    def _send(self, message: TaskPrompt | CorrectionPrompt) -> AgentReply:
        o = self.owner
        # the job's own tools travel in the reply schema; the CLI's tools stay off but web search when the tier allows it
        tools = ["--tools", WEB_SEARCH, "--allowedTools", WEB_SEARCH] if o.web_search else ["--tools", ""]
        command = [o.binary, "-p", "--output-format", "json", "--model", o.model, "--effort", o.effort,
                   "--system-prompt", self.system.text, "--json-schema", json.dumps(self.schema),
                   "--setting-sources", "", "--strict-mcp-config", "--mcp-config", str(o.no_mcp),
                   "--disable-slash-commands", "--exclude-dynamic-system-prompt-sections", *tools]
        if self.session_id:
            command += ["--resume", self.session_id]
        # The prompt goes on stdin: --tools takes a variable number of values and would swallow it.
        done = self._ran(command, message.text)
        try:
            out = json.loads(done.stdout)
        except json.JSONDecodeError:
            raise ClaudeCliError(f"claude -p exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300] or 'no output'}")
        if out.get("stop_reason") == "refusal":
            raise AgentRefused(str(out.get("result") or "refused"))
        _raise_unless_answered(done.returncode, out)
        self.session_id = out["session_id"]
        structured = out.get("structured_output")
        text = json.dumps(structured) if structured is not None else str(out.get("result") or "")
        u = out.get("usage") or {}
        return AgentReply(text, _answered(out) or o.model, self.session_id, {
            "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0),
            "cacheRead": u.get("cache_read_input_tokens", 0), "cacheWrite": u.get("cache_creation_input_tokens", 0),
            "costUsd": out.get("total_cost_usd", 0.0)})


class ClaudeCliConversations:

    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "medium", binary: str = "claude",
                 runner: Runner = _run, workdir: Path | None = None, timeout: int | None = None, web_search: bool = False):
        self.model, self.effort, self.binary, self.runner, self.timeout = model, effort, binary, runner, timeout
        self.web_search = web_search
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="perfrepair-agent-"))
        if not workdir:
            # a folder this client made goes with it
            weakref.finalize(self, shutil.rmtree, self.workdir, True)
        self.no_mcp = self.workdir / ".no-mcp.json"
        self.no_mcp.write_text(json.dumps({"mcpServers": {}}))

    def start(self, system: SystemPrompt, schema: dict) -> ClaudeCliSession:
        return ClaudeCliSession(self, system, schema)
