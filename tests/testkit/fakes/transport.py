"""The model transport, scripted: perf-repair's ScriptedConversations answering from knobs, numbered by call across conversations."""
from dataclasses import replace

from perfrepair.ai.runtime.agent import AgentRefused, ScriptedConversations
from perfrepair.ai.runtime.gateway.claude_cli import ClaudeCliError


def transport(answer, refuse_at=(), limit_at=(), crash_at=(), reported=None) -> ScriptedConversations:
    """answer: callable(task, conversation, turn), a list (one per call, its last kept) or one reply for every call. The n-th call
    raises instead when n is in refuse_at (AgentRefused), limit_at (a usage limit) or crash_at (the connection is lost). reported: the
    AgentReply fields every reply carries (usage, model, requestId), as a paying transport reports them."""
    calls = {"n": 0}

    def answered(task, conversation, turn):
        calls["n"] += 1
        n = calls["n"]
        if n in refuse_at:
            raise AgentRefused("declined")
        if n in limit_at:
            raise ClaudeCliError("usage limit reached")
        if n in crash_at:
            raise RuntimeError("connection lost")
        if callable(answer):
            return answer(task, conversation, turn)
        if isinstance(answer, list):
            return answer[min(n, len(answer)) - 1]
        return answer
    scripted = ScriptedConversations(answered)
    if reported:
        start = scripted.start

        def started(system, schema):
            conversation = start(system, schema)
            send = conversation._send
            conversation._send = lambda message: replace(send(message), **reported)
            return conversation
        scripted.start = started
    return scripted
