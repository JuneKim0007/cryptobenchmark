"""The authored global.yaml, read once: its document, providers.bundled checked, the test set beside it as Kotlin finds it, the known vectors against it.
A composition's document is the one CheckConfigKt resolved; Python merges no layers."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cryptobench.shared import paths
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.settings import bundled, config_check

LAYERS = "layers"
# paired with :config RunDocument.PASS_ORDER (apps/benchmark-runner/tests/test_parity_constants.py)
PASSES, PASS_ORDER = "passes", "passOrder"
DEVICE_STATE = "deviceState"


def layer_files(composition: Path | str, names) -> list[Path]:
    """Each layer path a composition lists, or CheckConfigKt's sources name, as the file Kotlin's Beside.authored reads."""
    return [paths.beside(composition, name) for name in names]


@dataclass(frozen=True)
class Authored:
    """Fields are properties, so a caller meets only the refusals of what it reads. document: the resolved settings; own: the file's keys as
    written; layers: CheckConfigKt's sources, each {path, sha256} as listed, empty for a file without layers."""
    path: Path
    document: dict
    own: dict | None = None
    layers: tuple = ()

    @property
    def layer_files(self) -> list[Path]:
        """Each source as a file, its own file last; a file without layers is its only source."""
        return layer_files(self.path, [layer["path"] for layer in self.layers]) if self.layers else [self.path]

    @property
    def bundled(self) -> list[dict]:
        return bundled.entries(self.document, self.path)

    @property
    def device_state(self) -> dict:
        """deviceState as the resolved settings hold it, {} when the run names no check; :config validated it."""
        return self.document.get(DEVICE_STATE) or {}

    @property
    def known_vectors(self) -> Path | None:
        value = self._selected("knownVectors")
        return paths.against(self.path, value) if value else None

    @property
    def test_set(self) -> Path | None:
        """Kotlin's AuthoredFiles reads the same file, so its rule, not paths.against."""
        value = self._selected("testSet")
        return paths.beside(self.path, value) if value else None

    def _selected(self, key: str):
        return (self.document.get("selection") or {}).get(key)


def read(global_file: Path | str) -> Authored:
    """A file without layers is read here, no JVM started; its bytes, not a reparse, are its settings."""
    own = read_yaml(global_file)
    if LAYERS not in own:
        return Authored(Path(global_file), own, own)
    checked = config_check.parsed(global_file)
    return Authored(Path(global_file), checked["resolved"], own, tuple(checked["sources"]))
