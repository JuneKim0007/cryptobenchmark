"""A derived config's run block with passes taken out: run.passes and an authored run.passOrder edited together, so :config accepts it."""
from __future__ import annotations

from cryptobench.shared.settings.authored import PASS_ORDER, PASSES


def without(run: dict, names) -> dict:
    out = {**run, PASSES: {name: entry for name, entry in (run.get(PASSES) or {}).items() if name not in names}}
    if PASS_ORDER in run:
        out[PASS_ORDER] = [name for name in run[PASS_ORDER] or [] if name not in names]
    return out
