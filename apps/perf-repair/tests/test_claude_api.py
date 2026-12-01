from types import SimpleNamespace

import pytest
from helpers import task

from perfrepair.dto.prompt import CorrectionPrompt, SystemPrompt
from perfrepair.ai.runtime.agent import AgentRefused
from cryptobench.shared.errors.failures import AgentFailed
from perfrepair.ai.runtime.gateway.claude_api import ClaudeClient, ClaudeConversations


class FakeMessages:
    def __init__(self, stop_reason="end_turn"):
        self.kwargs, self.stop_reason = None, stop_reason

    def create(self, **kwargs):
        self.kwargs = {**kwargs, "messages": list(kwargs["messages"])}
        return SimpleNamespace(
            stop_reason=self.stop_reason, stop_details=SimpleNamespace(explanation="declined"),
            content=[SimpleNamespace(type="text", text="{}")], model=kwargs["model"],
            usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=8,
                                  cache_creation_input_tokens=0))


class Failing:
    def create(self, **_):
        anthropic = pytest.importorskip("anthropic")
        raise anthropic.APIConnectionError(request=None, message="no\nroute")


CACHED_SYSTEM = [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]


def asked(messages, schema, *prompts):
    """The last request's user turns, system and output schema and the last reply's cached tokens; or the raised (type, message)."""
    convo = ClaudeConversations(client=SimpleNamespace(messages=messages)).start(SystemPrompt("t", "SYS"), schema)
    try:
        for prompt in prompts:
            reply = convo.ask(prompt)
    except (AgentRefused, AgentFailed) as e:
        return type(e).__name__, str(e)
    k = messages.kwargs
    return ([m["content"] for m in k["messages"] if m["role"] == "user"], k["system"], k["output_config"]["format"]["schema"],
            reply.usage["cacheRead"])


# id, the SDK's messages, the schema, the prompts asked in turn -> the request or the raise
@pytest.mark.parametrize("messages, schema, prompts, outcome", [
    pytest.param(FakeMessages, {"type": "object"}, [task("ITEM")], (["ITEM"], CACHED_SYSTEM, {"type": "object"}, 8),
                 id="one-turn-cached-system-and-schema"),
    pytest.param(FakeMessages, {}, [task("ITEM"), CorrectionPrompt("t", "FIX")], (["ITEM", "FIX"], CACHED_SYSTEM, {}, 8),
                 id="a-correction-resends-the-history-under-the-same-cached-system"),
    pytest.param(lambda: FakeMessages("refusal"), {}, [task("ITEM")], ("AgentRefused", "declined"), id="a-refusal-raises"),
    pytest.param(Failing, {}, [task("ITEM")], ("AgentFailed", "claude_api_failed: no route"), id="an-api-error-is-one-coded-line"),
])
def test_conversation(messages, schema, prompts, outcome):
    assert asked(messages(), schema, *prompts) == outcome


def test_only_run_lifetime_text_is_cached():
    messages = FakeMessages()
    ClaudeClient(client=SimpleNamespace(messages=messages)).request(task("PER-ITEM"), [{"role": "user", "content": "x"}], {})
    assert messages.kwargs["system"] == [{"type": "text", "text": "PER-ITEM"}]
