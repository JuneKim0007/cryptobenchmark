"""Stage step of grouping build: unknown items in batches → ClassifyKind on the engine → reviewed verdicts."""
from __future__ import annotations

from dataclasses import dataclass

from cryptobench.shared.paths import GroupingTree
from ....dto.classify import UNSURE, Batch, batch_ids, batches_document, read_batches
from ....dto.prompt import TaskPrompt
from ....dto.screen import Verdict
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.document.write import write_text
from ...runtime.agent import Conversations, ScriptedConversations
from ...runtime.engine.ask import Limits
from ...runtime.engine.decide import decide
from ...log.where import Where
from ...runtime.prompt import PromptLibrary
from .kind import ClassifyKind, charter
from .state import candidates, reviewed
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.log.crypto_log import INFO_LINE


def _dry_run(task: TaskPrompt, *_):
    return {"answers": [{"id": i, "answer": UNSURE, "reason": "dry run: no model was called"}
                        for i in batch_ids(task.item)]}


def dry_run() -> ScriptedConversations:
    """The dry-run gateway's stand-in, one per command, so what it records lasts only as long as the command."""
    return ScriptedConversations(_dry_run)


@dataclass(frozen=True)
class Reviewer:
    conversations: Conversations
    library: PromptLibrary
    limits: Limits = Limits()


def classify(paths: GroupingTree, batches: list[Batch], verdicts: dict[int, Verdict], reviewer: Reviewer,
             echo=INFO_LINE) -> tuple[dict[int, Verdict], str]:
    """The verdicts with the model's answers applied, and the outbox fingerprint they are sourced by."""
    paths.classify.mkdir(parents=True, exist_ok=True)
    write_json(paths.classify_batches, batches_document(batches))
    # the file, not the build's memory: what the log names is what the model is shown
    batches = read_batches(read_json(paths.classify_batches))
    kind = ClassifyKind(batches, paths)
    fixed = charter(reviewer.library, kind.inputs)
    state = decide(kind, fixed, reviewer.conversations, paths.classify, reviewer.limits, echo=echo,
                   where=Where("screening", "classify"), device=paths.root.parent)
    proposals = candidates(state, batches, fixed.fingerprint)
    write_text(paths.registry_candidates, dump_yaml(proposals))
    counts: dict[str, int] = {}
    for a in state.answers.values():
        counts[a.answer] = counts.get(a.answer, 0) + 1
    echo(f"classify: {sum(len(b.members) for b in batches)} unknown items in {len(batches)} batches, {counts}; "
         f"{len(proposals['candidates'])} candidates -> {paths.registry_candidates}")
    return reviewed(verdicts, state, fixed.fingerprint), fixed.fingerprint
