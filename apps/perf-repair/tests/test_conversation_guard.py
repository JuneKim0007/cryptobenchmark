import pytest
from helpers import SYSTEM, task

from perfrepair.dto.prompt import CorrectionPrompt
from perfrepair.ai.runtime.agent import ScriptedConversations

FIX = CorrectionPrompt("test", "fix it")


def scripted():
    return ScriptedConversations(lambda t, session, turn: {"item": t.item, "turn": turn})


def refusal(system, *turns):
    """The TypeError a conversation started with system raises on the last of turns (none: on its start)."""
    with pytest.raises(TypeError) as e:
        convo = scripted().start(system, {})
        for turn in turns:
            convo.ask(turn)
    return str(e.value)


# id, the system prompt and the turns asked -> the refusal of the prompt in the wrong place
@pytest.mark.parametrize("system, turns, refused", [
    pytest.param("SYS", (), "lifetime_mismatch: a conversation starts with a SystemPrompt, not str", id="start-with-text"),
    pytest.param(task("SYS"), (), "lifetime_mismatch: a conversation starts with a SystemPrompt, not TaskPrompt", id="start-with-a-task"),
    pytest.param(FIX, (), "lifetime_mismatch: a conversation starts with a SystemPrompt, not CorrectionPrompt",
                 id="start-with-a-correction"),
    pytest.param(SYSTEM, ("raw text",), "lifetime_mismatch: the first turn takes a TaskPrompt, not str", id="first-turn-text"),
    pytest.param(SYSTEM, (FIX,), "lifetime_mismatch: the first turn takes a TaskPrompt, not CorrectionPrompt",
                 id="first-turn-a-correction"),
    pytest.param(SYSTEM, (task("first"), task("again")),
                 "lifetime_mismatch: after the task takes a CorrectionPrompt or ToolResultPrompt, not TaskPrompt", id="a-second-task"),
])
def test_refused(system, turns, refused):
    assert refusal(system, *turns) == refused


def test_a_rejected_turn_is_not_recorded_and_the_session_continues():
    agent = scripted()
    convo = agent.start(SYSTEM, {})
    convo.ask(task("first", item="a"))
    with pytest.raises(TypeError):
        convo.ask(task("again"))
    assert convo.ask(FIX).text == '{"item": "a", "turn": 2}'
    assert [(n, t, m.text) for n, t, m in agent.turns] == [(1, 1, "first"), (1, 2, "fix it")]
    assert agent.systems == [SYSTEM]
