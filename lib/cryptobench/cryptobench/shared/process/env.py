"""The environment a child process gets: this process's, less what it must not see, plus what it is given."""
from __future__ import annotations

import os

from cryptobench.shared.log.attach import joining_env
from cryptobench.shared.log.flags import captured as logging_every_level

# the claude CLI bills an API key it finds before the logged-in subscription; the benchmark child needs none
WITHHELD_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def child_env(*, withheld=WITHHELD_ENV, captured: bool = False, joining: bool = False, **extra: str) -> dict[str, str]:
    """captured: the parent reads the child's output, so it logs every level; joining: the child joins this run."""
    env = {**{k: v for k, v in os.environ.items() if k not in withheld}, **(joining_env() if joining else {}), **extra}
    return logging_every_level(env) if captured else env
