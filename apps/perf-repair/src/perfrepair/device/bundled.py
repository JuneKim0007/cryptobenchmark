"""The bundled step, after the targets' detect and before the benchmark: the missing set, its suggestions (written with
fromApps suggest or apply), and bundled_missing through terminate for what no applied row covers; returns the entries to apply."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from cryptobench.shared.paths import RunTree
from cryptobench.shared.paths import BUNDLED_SUGGESTIONS
from ..catalog.bundled_providers import BUNDLED_PROVIDERS, BundledCatalog
from ..data_handler.inbound import RunContext
from ..dto.bundled import APPLY, OFF, BundledPolicy, Suggestions
from cryptobench.shared.log.event import END
from cryptobench.shared.document.write import write_text
from cryptobench.shared.log.emit import emit, step
from cryptobench.shared.stop.codes import CODES
from cryptobench.shared.stop.terminate import terminate
from cryptobench.shared.errors.validation import require
from ..validation.bundled import validate_suggestions
from .bundled_config import configured
from .bundled_missing import missing_set
from .bundled_suggest import suggest
from .missing_rows import ONLY_DEVICE_BUILDS, bundled_rows
from .primitives_missing import MissingList
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.log.crypto_log import INFO_LINE, process_log

CATALOG = f"catalog/{BUNDLED_PROVIDERS.name}"


def _write(folder: Path, policy: BundledPolicy, found: Suggestions) -> Path | None:
    path = RunTree(folder).bundled_suggestions
    if policy.fromApps == OFF:
        path.unlink(missing_ok=True)
        return None
    doc = found.to_json(policy.fromApps, CATALOG)
    require(BUNDLED_SUGGESTIONS, validate_suggestions(doc))
    return write_text(path, dump_yaml(doc))


def _events(found: Suggestions, from_apps: str) -> None:
    """missing always; the catalog's verdicts only when fromApps uses the catalog."""
    kinds = () if from_apps == OFF else ("matched", "blocked", "unmatched", "applied")
    lists = {"missing": [m.provider for m in found.missing],
             **{k: [f"{s.provider} {s.artifact}" for s in getattr(found, k)] for k in kinds}}
    for kind, items in lists.items():
        if items:
            emit("device", f"bundled.{kind}", END, outcome="ok", data={"items": items})


def check_bundled(folder: Path, apps: list[str], base: Path, policy: BundledPolicy,
                  on_device: bool, echo: Callable[[str], None] = INFO_LINE, missing: MissingList | None = None) -> list[dict]:
    """on_device: a host builds nothing, so what its base configures or a row matches stays missing and none is applied."""
    missing = missing or MissingList()
    in_base = configured(base)
    with step("device", "bundled") as s:
        platform = RunContext.load(RunTree(folder).manifest).probe.platform_providers()
        found = suggest(missing_set(folder, apps, platform, in_base if on_device else frozenset()), BundledCatalog.load(),
                        on_device and policy.fromApps == APPLY)
        written = _write(folder, policy, found)
        _events(found, policy.fromApps)
        s.count(**found.counts())
        if written:
            s.wrote(written)
    if written:
        nothing = f"; nothing applied: {ONLY_DEVICE_BUILDS}" if policy.fromApps == APPLY and not on_device else ""
        echo(f"device bundled: {', '.join(f'{k} {n}' for k, n in found.counts().items())}; wrote {written}{nothing}")
    # before terminate, whose stop would leave the list without them
    missing.put("bundled", bundled_rows(found, policy, on_device, in_base))
    left = found.left()
    if left:
        detail = "; ".join(m.text() for m in left)
        action = terminate("bundled_missing", detail, stage="device", step="bundled", data={"items": [m.provider for m in left]})
        process_log.derive(process="device").crypto_log(None, "bundled_still_missing", f"{action}: {detail}; {CODES['bundled_missing'].next}")
    return [a.entry for a in found.applied]
