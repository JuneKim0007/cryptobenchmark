"""A role's token budget, checked once for every role: system prompt plus task message by chars/4, before any call;
and its spend cap, the real tokens one command may use: reached, it halts the command as a provider failure does."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ....dto.prompt import CorrectionPrompt, SystemPrompt, TaskPrompt
from cryptobench.shared.errors.failures import AgentFailed
from cryptobench.shared.errors.input_error import InputError

CHARS_PER_TOKEN = 4


class OverBudget(InputError):
    pass


class SpendCapReached(AgentFailed):
    """Every later model call and app would pass the cap too."""


@dataclass
class Budget:
    key: str
    tokens: int
    spend: int | None = None
    # one command's spend: every job and tier spawned for it shares this budget
    used: int = field(default=0, compare=False)
    costUsd: float = field(default=0.0, compare=False)

    def spent(self, tokens: dict | None, cost: float | None) -> None:
        """Every token the transport reported, cache reads and writes included, and the cost where it gave one."""
        self.used += sum((tokens or {}).values())
        self.costUsd += cost or 0.0

    def check(self) -> None:
        """SpendCapReached once this command's tokens pass the cap."""
        if self.spend is not None and self.used > self.spend:
            raise SpendCapReached("spend_cap_reached", f"{self.key.rsplit('.', 1)[0]}.spendCap is {self.spend}, the command has used "
                                  f"{self.used} tokens (${self.costUsd:.4f} where reported)")


@dataclass(frozen=True)
class Fit:
    message: TaskPrompt
    narrowedFrom: int | None = None


def measure(system: SystemPrompt, message: TaskPrompt | CorrectionPrompt) -> int:
    return -(-(len(system.text) + len(message.text)) // CHARS_PER_TOKEN)


def fit(budget: Budget | None, system: SystemPrompt, message: TaskPrompt, narrow: Callable[[], TaskPrompt] | None) -> Fit:
    """The message to send; over budget, the kind's narrowed one; still over, a coded stop. Never a cut message."""
    size = measure(system, message)
    if budget is None or size <= budget.tokens:
        return Fit(message)
    narrowed = narrow() if narrow else None
    final = measure(system, narrowed) if narrowed else size
    if final > budget.tokens:
        before = f" ({size} before the exact-fact prefilter)" if narrowed else ""
        raise OverBudget(f"over_budget: {budget.key} is {budget.tokens}, item {message.item} measures {final} tokens "
                         f"by chars/4{before}")
    return Fit(narrowed, size)
