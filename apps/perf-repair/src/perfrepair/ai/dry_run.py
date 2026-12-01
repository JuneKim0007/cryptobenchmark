"""--dry-run's stand-in for the model: each command's scripted reply, no model called."""
from __future__ import annotations

from typing import Callable

from .runtime.agent import ScriptedConversations

NO_MODEL = "dry run: no model was called"


def scripted(reply: Callable) -> Callable[[], ScriptedConversations]:
    """One ScriptedConversations per command, so what it records lasts only as long as the command."""
    return lambda: ScriptedConversations(reply)
