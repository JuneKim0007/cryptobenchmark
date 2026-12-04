"""The code each refusal of a stale or malformed file, a wrong benchmark root or a pipeline without a manifest carries; an exception type
is an uncoded bug of exactly that type."""
import json
from types import SimpleNamespace

import pytest

from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.paths import AppTree
from cryptobench.shared.results.manifest import manifest_file, read_manifest
from cryptobench.shared.stop.exit_line import coded
from perfrepair.ai.parse.grouping_assign.state import apply
from perfrepair.ai.runtime.engine.kind import Unreplayable
from perfrepair.ai.runtime.engine.replay import project
from perfrepair.ai.runtime.engine.outbox import Outbox
from perfrepair.data_handler.inbound.primitives import read_primitives
from perfrepair.data_handler.inbound.results import read_results, summarise
from perfrepair.data_handler.inbound.run_context import RunContext
from perfrepair.data_handler.outbound import benchmark_root, run_pipeline
from perfrepair.data_handler.outbound.benchmark_runner import check_dependencies
from perfrepair.dto.decision import OutboxRecord
from perfrepair.dto.interop import section_results
from perfrepair.dto.primitives import KEY, SCHEMA_LINE
from perfrepair.dto.replacement import Replacement
from perfrepair.dto.run_log import LogEntry
from perfrepair.repair.edit.app import edit_app, read_source

HEADER = "\t".join(KEY)


def table(text):
    def read(tmp, _root, _patch):
        (tmp / "primitives.tsv").write_text(text)
        read_primitives(tmp)
    return read


def outbox(name, record):
    def read(tmp, _root, _patch):
        (tmp / "box").mkdir()
        (tmp / "box" / name).write_text(json.dumps(record))
        Outbox(tmp / "box", "0123456789ab").records()
    return read


def replaced(scopes, *, twice=False, file="a.kt"):
    """edit_app over one replacement of scope s, with the scopes given as {id: app}; no unit holds it."""
    def edit(tmp, _root, _patch):
        known = {s: SimpleNamespace(app=app, file=file) for s, app in scopes.items()}
        edit_app(known, [Replacement("s", "replace", None, (), (), "r")] * (1 + twice), tmp, AppTree(tmp, "app"), None, [])
    return edit


def outside(tmp, _root, _patch):
    from perfrepair.repair.edit.app import _source_file
    _source_file(tmp, "../x.kt")


def latin_1_source(tmp, _root, _patch):
    (tmp / "a.kt").write_bytes("val s = \"é\"\n".encode("latin-1"))
    read_source(tmp / "a.kt")


def short_process(tmp, _root, _patch):
    case = lambda runs: {"cases": [{"id": "c", "type": "T", "algorithm": "A", "provider": "P", "operation": "OP", "metrics": {"timeNs": {"runs": runs}}}]}
    (tmp / "benchmark.json").write_text(json.dumps(case([1, 2, 3])))
    (tmp / "p1.json").write_text(json.dumps(case([1, 2])))
    read_results(tmp / "benchmark.json", {}, [tmp / "p1.json"])


KNOWN = SimpleNamespace(taken=lambda _group: True)
ITEM = SimpleNamespace(key="i", id="i", family="f")
NEW_GROUP = OutboxRecord(2, "i", "decided", 1, 1, {"group": "", "newGroup": {"id": "g", "description": "d"}, "amend": [], "reason": "r"})


def known_group(_tmp, _root, _patch):
    apply(KNOWN, NEW_GROUP, ITEM)


def replayed_known_group(_tmp, _root, _patch):
    """The same record read back from an outbox."""
    project(SimpleNamespace(items=lambda: [ITEM], empty=lambda: KNOWN, apply=lambda state, item, r: apply(state, r, item)), [NEW_GROUP])


def replayed_gone_item(_tmp, _root, _patch):
    """A record whose item left, replayed by a kind with no stand-in for a gone item, as classify."""
    project(SimpleNamespace(items=lambda: [], empty=lambda: KNOWN, apply=lambda state, item, r: None), [NEW_GROUP])


def no_manifest(tmp, root, patch):
    patch.setenv("FAKE_NO_MANIFEST", "1")
    run_pipeline(tmp / "c.yaml", tmp / "out", benchmark=root, echo=None, device=tmp)


def dependencies_fail(printed):
    def check(tmp, root, _patch):
        (root / "apps/benchmark-runner/dependencies.py").write_text(f"import sys; sys.exit({printed!r})")
        check_dependencies(None, False, root)
    return check


def manifest_listing(files):
    """A device folder's manifest whose files section is files, and its folder."""
    def read(tmp):
        (tmp / "manifest.yaml").write_text(f"schemaVersion: 1\nmode: host\ndeviceId: d\nruntime: {{}}\nproviders: []\nfiles: {json.dumps(files)}\n")
        return read_manifest(tmp / "manifest.yaml")
    return read


def a_listed_file_gone(tmp, _root, _patch):
    manifest_file(*manifest_listing({"benchmark": "benchmark/benchmark.json"})(tmp), "benchmark")


def a_key_not_listed(tmp, _root, _patch):
    RunContext(tmp / "manifest.yaml", *manifest_listing({})(tmp)).trial


RECORD = OutboxRecord(3, "c", "dropped", 1, 1).to_json()

# id, the refusal (given the test's folder, a benchmark root, monkeypatch), its code or, for an uncoded bug, its type
REFUSALS = [
    ("a-table-of-another-schema", table(f"#schemaVersion\t2\n{HEADER}\n"), "unsupported_schema_version"),
    ("a-table-with-another-header", table(f"{SCHEMA_LINE}\nx\ty\n"), "artifact_invalid"),
    ("a-table-with-odd-medians", table(f"{SCHEMA_LINE}\n{HEADER}\tz.q\n"), "artifact_invalid"),
    ("a-table-with-a-short-line", table(f"{SCHEMA_LINE}\n{HEADER}\nx\n"), "artifact_invalid"),
    ("an-empty-table", table(""), "artifact_invalid"),
    ("groups-without-an-interop-section", lambda *_: section_results({}), "missing_field"),
    ("runs-no-summary-can-be-made-of", lambda *_: summarise([[float("nan")]], "x"), "artifact_invalid"),
    ("process-files-that-are-not-the-merged-runs", short_process, "artifact_invalid"),
    ("an-outbox-with-a-gap", outbox("000002.json", RECORD), "artifact_invalid"),
    ("an-outbox-record-of-another-number", outbox("000001.json", RECORD), "artifact_invalid"),
    ("an-outbox-record-with-an-unknown-outcome", outbox("000001.json", {**RECORD, "outcome": "x"}), "artifact_invalid"),
    ("an-outbox-record-without-a-field", outbox("000001.json", {"schemaVersion": RECORD["schemaVersion"], "outcome": "dropped"}), "artifact_invalid"),
    ("a-run-log-with-an-unknown-status", lambda *_: LogEntry.from_json({"status": "x"}), "artifact_invalid"),
    ("a-just-decided-record-that-makes-a-known-group", known_group, Unreplayable),
    ("a-replayed-record-that-makes-a-known-group", replayed_known_group, "artifact_invalid"),
    ("a-replayed-record-whose-item-left", replayed_gone_item, "artifact_invalid"),
    ("a-replacement-of-an-unknown-scope", replaced({}), "artifact_invalid"),
    ("two-replacements-of-one-scope", replaced({"s": "app"}, twice=True), "artifact_invalid"),
    ("a-replacement-of-another-app-s-scope", replaced({"s": "other"}), "artifact_invalid"),
    ("a-replacement-in-no-unit", replaced({"s": "app"}), "artifact_invalid"),
    ("a-scope-outside-the-app", outside, "artifact_invalid"),
    ("a-source-that-is-not-utf-8", latin_1_source, "edit_invalid"),
    ("a-benchmark-root-that-is-not-one", lambda tmp, *_: benchmark_root(tmp / "nowhere"), "invalid"),
    ("a-pipeline-that-wrote-no-manifest", no_manifest, "pipeline_failed"),
    ("a-dependency-check-without-a-code", dependencies_fail("words"), "pipeline_failed"),
    ("a-dependency-check-with-a-code", dependencies_fail("error: missing_file: g.yaml"), "missing_file"),
    ("a-file-the-manifest-lists-that-is-gone", a_listed_file_gone, "missing_file"),
    ("a-file-the-manifest-does-not-list", a_key_not_listed, "missing_file"),
]


@pytest.mark.parametrize("refuse, expected", [pytest.param(*row[1:], id=row[0]) for row in REFUSALS])
def test_refusal_code(tmp_path, bench_root, monkeypatch, refuse, expected):
    with pytest.raises(Exception) as e:
        refuse(tmp_path, bench_root, monkeypatch)
    want = (None, False, expected) if isinstance(expected, type) else (expected, True, type(e.value))
    assert (code_of(e.value), coded(e.value), type(e.value)) == want, repr(e.value)
