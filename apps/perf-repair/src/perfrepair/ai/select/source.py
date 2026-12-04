"""DossierSource: what Select asks about one app, read from its dossiers.json; SelectJob and the replay use every source alike. A source
holds no state: empty() builds it, the loop owns it."""
from __future__ import annotations

from pathlib import Path

from cryptobench.shared.paths import AppTree
from ... import run_dir as rd
from ...dto.perf_mode import GENERIC_MODE
from ...validation.dossiers.document import perf_of
from ..runtime.engine.replay import history


class DossierSource:
    """A source gives: folder (its outbox's), items(), empty(), evidence(), decide(), edits_code(), apply(), documents(), state_problems(),
    document_problems(); SelectJob replays through the same evidence and gone."""

    def __init__(self, run_path: Path, app: str):
        self.app, self.paths = app, AppTree(run_path, app)
        self.doc = rd.read_dossiers(self.paths.dossiers)
        self.perf = perf_of(self.doc) or GENERIC_MODE

    gone = staticmethod(history)

    def evidence(self, item) -> str:
        return item.evidence
