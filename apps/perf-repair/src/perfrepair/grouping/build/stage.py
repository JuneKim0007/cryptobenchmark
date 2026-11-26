from __future__ import annotations

from collections import Counter
from pathlib import Path

from cryptobench.shared.paths import GroupingTree
from ...ai.parse.algorithm_classify.command import Reviewer, classify
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.names import Names
from ...data_handler.inbound import RunContext
from cryptobench.shared.catalogue.grouping import items_document, profiles_document
from ...dto.screen import CODE_GROUPED, screen_document
from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.digest.tree import byte_digest
from cryptobench.shared.document.write import write_texts
from cryptobench.shared.log.emit import step
from ...probe.identified import alias_conflicts, identified
from ...screen.catalog import Catalog
from ...screen.evidence import batches, unknown_evidence
from ...screen.stage import screen_items
from cryptobench.shared.stop.terminate import terminate
from cryptobench.shared.errors.validation import require
from ...validation import validate_screen
from ...validation.grouping.items import validate_items
from .items import build
from cryptobench.shared.log.crypto_log import INFO_LINE

INPUTS = ("probe", "trial")
OPTIONAL = ("inventory", "prepared", "benchmark")


def build_stage(manifest_path: Path, run: Path, catalog: Catalog, reviewer: Reviewer | None = None,
                families: Families | None = None, echo=INFO_LINE) -> GroupingTree:
    """reviewer: given only with device.screening.aiReview; it classifies the unknown items before screen.json is written."""
    with step("grouping", "build") as s:
        paths, items, verdicts, names = _build(manifest_path, run, catalog, reviewer, families, echo)
        conflicts = alias_conflicts(names)
        for alias, why in conflicts:
            terminate("alias_conflict", why, stage="grouping", step="build", item=alias)
        s.count(items=len(items), verdicts=len(verdicts), aliasConflicts=len(conflicts),
                codeGrouped=sum(1 for v in verdicts.values() if v.status in CODE_GROUPED),
                catalogGrouped=sum(1 for i in items if identified(i, verdicts)
                                   and verdicts[i.id].status not in CODE_GROUPED))
        s.wrote(paths.screen, paths.profiles, paths.items)
    return paths


def _screened(context: RunContext, items, profiles, catalog: Catalog) -> dict:
    with step("screening", "screen", detail=f"catalog {catalog.source}") as s:
        verdicts = screen_items(catalog.screening, context.names, items, profiles)
        s.count(**dict(sorted(Counter(v.status for v in verdicts.values()).items())))
    return verdicts


def _build(manifest_path: Path, run: Path, catalog: Catalog, reviewer: Reviewer | None, families: Families | None,
           echo) -> tuple[GroupingTree, list, dict, Names]:
    context = RunContext.load(manifest_path, families=families)
    missing = [k for k in INPUTS if context.file(k) is None]
    require(str(manifest_path), [f"files.{k}: absent; the grouping stage needs it" for k in missing])
    present = {k: getattr(context, k) for k in OPTIONAL if context.file(k) is not None}
    items, profiles = build(context.probe, context.names, context.trial, context.families, **present)
    require("items", validate_items(items, profiles, context.families))
    verdicts = _screened(context, items, profiles, catalog)
    require("screen", validate_screen(verdicts, items))
    paths = GroupingTree(run)
    paths.root.mkdir(parents=True, exist_ok=True)
    review = None
    if reviewer is not None:
        verdicts, review = classify(paths, batches(unknown_evidence(context, items, verdicts)), verdicts, reviewer, echo)
        require("screen", validate_screen(verdicts, items, review))
    items_text, profiles_text = json_text(items_document(items)), json_text(profiles_document(profiles))
    built = {"items": byte_digest(items_text.encode()), "profiles": byte_digest(profiles_text.encode())}
    # screen.json first: its absence reads as "built without screening"; any later partial rename fails its digests
    write_texts([(paths.screen, json_text(screen_document(verdicts, catalog.identity(), built, review))),
                 (paths.profiles, profiles_text), (paths.items, items_text)])
    return paths, items, verdicts, context.names
