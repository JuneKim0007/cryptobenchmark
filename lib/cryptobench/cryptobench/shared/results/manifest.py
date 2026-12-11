"""results/<device_id>/manifest.yaml: what a finished run wrote, measured and survived; written here, and read back typed (BenchmarkManifest)."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from cryptobench.shared.catalogue.engine_operations import operations
from cryptobench.shared.catalogue.names import fold
from cryptobench.shared.device import clocks
from cryptobench.shared.device.capture import runtime as capture_runtime
from cryptobench.shared.device.identity import device_id
from cryptobench.shared import paths
from cryptobench.shared.results import run_inputs
from cryptobench.shared.settings.effective_view import AnalysisView
from cryptobench.shared.document.document import REFUSED, DocumentKind, found, parse_yaml, read_yaml
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.stats.units import DisplayUnits
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import MANIFEST, write_text
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.stdout import WROTE
from cryptobench.shared.document.document import read_json

MANIFEST_DOC = DocumentKind("manifest", 1)
MODES = ("host", "device")


def runtime(measured, captured, files):
    document = dict(measured["runtime"] if measured else captured)
    if "clocks" in files:
        paths = files["clocks"] if isinstance(files["clocks"], list) else [files["clocks"]]
        document["cpuLocked"] = clocks.runtime_locked(paths)
    return document


def units(files):
    """analysis.units as :config wrote it into effective.yaml: the display units every view of this run reads."""
    effective = read_yaml(files["effective"]) if "effective" in files else {}
    return {"units": AnalysisView(effective).units} if found(effective, "analysis.units") else {}


def estimated_mark(energy_files):
    """The manifest's mark of a run whose energy is estimated; a measured run has none."""
    paths = energy_files if isinstance(energy_files, list) else [energy_files] if energy_files else []
    documents = [read_json(path) for path in paths]
    sources = sorted({d["source"] for d in documents if d.get("kind") == "estimated"})
    return {"energy": {"source": ", ".join(sources), "kind": "estimated"}} if sources else {}


def survived(problems):
    """Each line once, in first order: a skip every process meets is one line here; the block records keep each process's."""
    return {"problems": list(dict.fromkeys(problems))} if problems else {}


def as_paths(files, single=False):
    """Each per-process file map {process folder: path} as its paths, a stopped run's too; single: a single run's as its one path."""
    return {key: (next(iter(value.values())) if single else list(value.values())) if isinstance(value, dict) else value for key, value in files.items()}


def manifest(results, mode, configuration, files, problems=(), partial=None, absent=(), resumed=(), run=None, device_state=None):
    """partial: the record of a run that stopped, which marks the manifest unfinished (paths.finished); absent: the absent_entries.py entries
    a same-identity rerun fills, finished or not; resumed: per pass the blocks an earlier
    run measured and this one kept; run: the run's record (run_record.py), the identity of every block it wrote; device_state: state.checked's
    snapshots."""
    files = as_paths(files)

    def load(key):
        text = files[key].read_text()
        return json.loads(text) if files[key].suffix == ".json" else parse_yaml(text, str(files[key]))
    probe = load("probe") if "probe" in files else {}
    measured = load("benchmark") if "benchmark" in files else None
    captured = capture_runtime(probe)
    counted = {"prepared": ("prepared", "cases"), "skipped": ("skipped", "skipped"), "measured": ("benchmark", "cases")}
    document = {
        "schemaVersion": MANIFEST_DOC.version,
        "mode": mode,
        "config": str(configuration),
        "deviceId": device_id(captured),
        "inputs": run_inputs.digests(configuration),
        **({"run": run} if run else {}),
        "runtime": runtime(measured, captured, files),
        "providers": [{"name": p["name"], "precedence": p["precedence"], "serviceCount": len(p.get("services") or [])}
                      for p in probe.get("providers") or []],
        "files": {key: [path.relative_to(results).as_posix() for path in value] if isinstance(value, list)
                  else value.relative_to(results).as_posix() for key, value in files.items()},
        "counts": {count: len((measured if key == "benchmark" else load(key)).get(field) or [])
                   for count, (key, field) in counted.items() if key in files},
        "operations": operations(),
    } | units(files) | estimated_mark(files.get("energy")) | survived(problems) | ({"resumed": list(resumed)} if resumed else {}) | ({"partial": partial} if partial else {}) \
        | ({"absent": list(absent)} if absent else {}) | ({"deviceState": device_state} if device_state else {})
    process_log.data(WROTE, write(results, document))


def write(results, document):
    """manifest.yaml replaced whole through its hidden temporary; every writer of a manifest goes through here."""
    return write_text(paths.RunTree(results).manifest, dump_yaml(document), staging=MANIFEST)


def add_to_manifest(results, added):
    document = MANIFEST_DOC.read(paths.RunTree(results).manifest)
    document["files"].update({key: value.relative_to(results).as_posix() for key, value in added.items()})
    process_log.data(WROTE, write(results, document))


def _operations(value) -> dict[str, tuple[str, ...]] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or not all(isinstance(v, list) for v in value.values()):
        raise ValueError("invalid: manifest operations, a map of engine type to its operations")
    return {str(t): tuple(map(str, ops)) for t, ops in value.items()}


def _units(value) -> dict:
    DisplayUnits.parse(value)
    return dict(value or {})


@dataclass(frozen=True)
class ProviderEntry:
    name: str
    precedence: int
    serviceCount: int


@dataclass
class BenchmarkManifest:
    """The runner's manifest as perf-repair reads it, and what a delta merge adds; to_json gives back the fields as written, in its order."""
    mode: str
    config: str
    runtime: dict
    providers: list[ProviderEntry]
    files: dict[str, str | list[str]]
    counts: dict[str, int] = field(default_factory=dict)
    deviceId: str = ""
    inputs: dict[str, str] = field(default_factory=dict)
    # analysis.units as written; absent: effective.yaml named none
    units: dict = field(default_factory=dict)
    # per engine type the operations the harness times
    operations: dict[str, tuple[str, ...]] | None = None
    energy: dict | None = None
    problems: tuple[str, ...] = ()
    resumed: tuple[dict, ...] = ()
    partial: dict | None = None
    absent: tuple[dict, ...] = ()
    deltas: tuple[dict, ...] = ()
    retried: tuple[str, ...] = ()
    # the run's record (cryptobench shared/results/run_record.py)
    run: dict = field(default_factory=dict)

    @property
    def display_units(self) -> DisplayUnits:
        return DisplayUnits.parse(self.units)

    def operations_of(self, engine_type: str) -> tuple[str, ...] | None:
        """Empty: the type falls back to TYPE_DEFAULT, whose invocation times nothing; None: not recorded."""
        if self.operations is None:
            return None
        return {fold(t): ops for t, ops in self.operations.items()}.get(fold(engine_type), ())

    def to_json(self) -> dict:
        optional = {"units": self.units, "energy": self.energy, "problems": list(self.problems),
                    "resumed": list(self.resumed), "partial": self.partial, "absent": list(self.absent), "deltas": list(self.deltas), "retried": list(self.retried)}
        return {"schemaVersion": MANIFEST_DOC.version, "mode": self.mode, "config": self.config, "deviceId": self.deviceId,
                "inputs": self.inputs, **({"run": self.run} if self.run else {}), "runtime": self.runtime, "providers": [vars(p) for p in self.providers], "files": self.files,
                "counts": self.counts,
                **({"operations": {t: list(o) for t, o in self.operations.items()}} if self.operations is not None else {}),
                **{key: value for key, value in optional.items() if value}}

    @classmethod
    def from_json(cls, doc: dict) -> "BenchmarkManifest":
        MANIFEST_DOC.check(doc)
        if doc.get("mode") is None:
            raise InputError("missing_field: manifest: mode")
        if doc.get("mode") not in MODES:
            raise InputError(f"invalid: manifest mode {doc.get('mode')!r}, one of {MODES}")
        if not doc.get("deviceId"):
            raise ValueError("manifest_without_device_id; rerun the benchmark")
        return cls(doc["mode"], doc.get("config", ""), doc.get("runtime") or {},
                   [ProviderEntry(p["name"], int(p["precedence"]), int(p.get("serviceCount", 0)))
                    for p in doc.get("providers") or []],
                   doc.get("files") or {}, doc.get("counts") or {}, doc["deviceId"],
                   doc.get("inputs") or {}, _units(doc.get("units")), _operations(doc.get("operations")),
                   doc.get("energy"), tuple(doc.get("problems") or ()), tuple(doc.get("resumed") or ()), doc.get("partial"),
                   tuple(doc.get("absent") or ()), tuple(doc.get("deltas") or ()), tuple(doc.get("retried") or ()), doc.get("run") or {})


def not_device_results(folder: Path) -> str:
    return f"not_device_results: {folder} has no {paths.MANIFEST}; pass <root>/<device id>"


def read_manifest(path: Path, missing=REFUSED) -> tuple[BenchmarkManifest, Path]:
    """missing: what a folder without a manifest gives, else it is refused as not device results."""
    path = Path(path)
    if not path.is_file():
        if missing is not REFUSED:
            return missing
        raise ValueError(not_device_results(path.parent))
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
        raise InputError(f"missing_file: {path} (manifest files.{key})", path)
    return path


def display_units(device: Path) -> DisplayUnits:
    """The units every view of this device folder shows; a folder without a manifest (a test, a hand-made one) the defaults."""
    path = paths.RunTree(device).manifest
    found = read_manifest(path, missing=None)
    return DisplayUnits() if found is None else found[0].display_units
