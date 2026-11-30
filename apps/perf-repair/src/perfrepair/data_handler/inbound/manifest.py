from __future__ import annotations

from pathlib import Path

from cryptobench.shared.paths import RunTree
from ... import run_dir as rd
from ...dto import BenchmarkManifest
from cryptobench.shared.stats.units import DisplayUnits
from cryptobench.shared.document.document import REFUSED, read_yaml


def read_manifest(path: Path, missing=REFUSED) -> tuple[BenchmarkManifest, Path]:
    """missing: what a folder without a manifest gives, else it is refused as not device results."""
    path = Path(path)
    if not path.is_file():
        if missing is not REFUSED:
            return missing
        raise ValueError(rd.not_device_results(path.parent))
    doc = read_yaml(path)
    return BenchmarkManifest.from_json(doc), path.parent.resolve()


def manifest_file(manifest: BenchmarkManifest, base: Path, key: str) -> Path | None:
    rel = manifest.files.get(key)
    if rel is None:
        return None
    if not isinstance(rel, str):
        raise TypeError(f"manifest files.{key} is a list; read it with manifest.files[{key!r}]")
    path = (Path(base) / rel).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"manifest files.{key} = {rel} does not exist under {base}")
    return path


def display_units(device: Path) -> DisplayUnits:
    """The units every view of this device folder shows; a folder without a manifest (a test, a hand-made one) the defaults."""
    path = RunTree(device).manifest
    found = read_manifest(path, missing=None)
    return DisplayUnits() if found is None else found[0].display_units
