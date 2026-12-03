"""What a device folder says is done, and its one writer: runs/run_<id>.json, each <app>/finished.json, device.yaml."""
from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

from cryptobench.shared.paths import DEVICE, AppTree, RunTree
from cryptobench.shared.errors.input_error import InputError
from ..dto.device import DeviceRecord
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.document.document import DocumentKind, read_yaml
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.document.write import write_text
from cryptobench.shared.process.lock import DeviceLock
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.optional import optional

OVERWRITE, RESUME, SKIP = "overwrite", "resume", "skip"
ON_EXISTING = (OVERWRITE, RESUME, SKIP)
RUNNING, DONE, FAILED, STOPPED = "running", "done", "failed", "stopped"
SCHEMA_VERSION = FINISHED_SCHEMA = 1
RUN_DOC, FINISHED_DOC = DocumentKind("run record", SCHEMA_VERSION), DocumentKind("finished.json", FINISHED_SCHEMA)
STAMP = "%Y%m%dT%H%M%SZ"


def load_device_record(device: Path) -> tuple[DeviceRecord | None, str | None]:
    """The record, or None and why: absent, or unreadable; either means every stage it would vouch for reruns."""
    return optional(RunTree(device).device, _device_record, (None, f"no {DEVICE}"))


def _device_record(path: Path) -> tuple[DeviceRecord | None, str | None]:
    try:
        return DeviceRecord.from_json(read_yaml(path)), None
    except (ValueError, KeyError, TypeError) as e:
        return None, f"{DEVICE} unreadable ({e})"


def write_device_record(device: Path, record: DeviceRecord) -> Path:
    return write_text(RunTree(device).device, dump_yaml(record.to_json()), durable=True)


def vouch_manifest(device: Path) -> None:
    """A step that only added files to manifest.yaml: device.yaml records its digest again, so no stage reruns for it."""
    record, _ = load_device_record(device)
    if record is not None:
        write_device_record(device, replace(record, manifest=file_digest(RunTree(device).manifest)))


def drop_device_record(device: Path) -> None:
    (RunTree(device).device).unlink(missing_ok=True)


def run_path(device: Path, run_id: str) -> Path:
    return RunTree(device).run_record(run_id)


def _read(path: Path, kind: DocumentKind) -> dict | None:
    try:
        doc = read_json(path)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and kind.accepts(doc.get("schemaVersion")) else None


def _finished(paths: AppTree) -> dict | None:
    """None when absent or unreadable, so a cut or hand-edited file reruns the app instead of failing it every run."""
    doc = _read(paths.finished, FINISHED_DOC)
    return doc if doc is not None and isinstance(doc.get("inputs"), dict) else None


def _stamp(device: Path) -> str:
    # a generated id is never an existing run's, so two runs in one second do not overwrite each other
    base = time.strftime(STAMP, time.gmtime())
    run_id, n = base, 1
    while run_path(device, run_id).exists():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class RunRecord:
    """One guide run on one device folder; holds the folder's lock until close()."""

    def __init__(self, device: Path, doc: dict, lock: DeviceLock):
        self.device, self.doc, self.lock = Path(device), doc, lock
        self.started: set[str] = set()

    @property
    def id(self) -> str:
        return self.doc["id"]

    @property
    def path(self) -> Path:
        return run_path(self.device, self.id)

    @classmethod
    def open(cls, device: Path, run_id: str | None = None, on_existing: str = OVERWRITE,
             digests: dict | None = None, settings: dict | None = None) -> RunRecord:
        """run_id None takes a new timestamp id; a named one that exists follows on_existing. device_busy, run_exists.
        settings: the settings tree a facade run resolved; a resumed record keeps its own when none is given."""
        lock = DeviceLock.take(device)
        try:
            run_id = run_id or _stamp(device)
            path = run_path(device, run_id)
            kept = optional(path, lambda found: _read(found, RUN_DOC), None)
            if path.exists() and on_existing == SKIP:
                raise InputError(f"run_exists: run {run_id} has a record ({path}); onExisting skip runs nothing")
            if path.exists() and on_existing == OVERWRITE:
                cls._clear(device)
                kept = None
            doc = kept or {"schemaVersion": SCHEMA_VERSION, "id": run_id, "start": _now(), "apps": {}}
            record = cls(device, {**doc, "onExisting": on_existing, "digests": digests or {},
                                  "device": {"status": RUNNING}, **({"settings": settings} if settings else {})}, lock)
            record._write()
            return record
        except BaseException:
            lock.release()
            raise

    @staticmethod
    def _clear(device: Path) -> None:
        for folder in RunTree(device).apps():
            AppTree(device, folder.name).finished.unlink(missing_ok=True)
        drop_device_record(device)

    def _write(self) -> None:
        self.doc["updated"] = _now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.path, self.doc, durable=True)

    @property
    def device_status(self) -> str:
        return self.doc["device"]["status"]

    def device_done(self, status: str = DONE, step: str | None = None, reason: str = "") -> None:
        self.doc["device"] = {"status": status, **({"step": step, "reason": reason} if status != DONE else {})}
        self._write()

    def app_step(self, app: str, step: str) -> None:
        """The first step of an app this run: its done mark and its report go, so a stop leaves no stale one."""
        if app not in self.started:
            self.started.add(app)
            paths = AppTree(self.device, app)
            for path in (paths.finished, paths.report, paths.report_md):
                path.unlink(missing_ok=True)
        self.doc["apps"][app] = {"status": RUNNING, "step": step}
        self._write()

    def app_done(self, app: str, inputs: dict, outcome: str) -> None:
        """A terminal outcome: the same inputs on a later run need no step."""
        write_json(AppTree(self.device, app).finished,
                   {"schemaVersion": FINISHED_SCHEMA, "inputs": inputs, "outcome": outcome}, durable=True)
        self.doc["apps"][app] = {**self.doc["apps"].get(app, {}), "status": DONE, "outcome": outcome}
        self._write()

    def app_failed(self, app: str, step: str, reason: str, status: str = FAILED) -> None:
        AppTree(self.device, app).finished.unlink(missing_ok=True)
        self.doc["apps"][app] = {"status": status, "step": step, "reason": reason}
        self._write()

    def is_done(self, app: str, inputs: dict) -> bool:
        doc = _finished(AppTree(self.device, app))
        # a JSON round trip, so a tuple in the inputs compares as the list the file holds
        return doc is not None and doc["inputs"] == json.loads(json.dumps(inputs))

    def app_reused(self, app: str) -> str:
        """The outcome the reused app reached when it was done."""
        outcome = (_finished(AppTree(self.device, app)) or {}).get("outcome", "")
        self.doc["apps"][app] = {"status": DONE, "outcome": outcome, "reused": True}
        self._write()
        return outcome

    def close(self) -> None:
        self.lock.release()
