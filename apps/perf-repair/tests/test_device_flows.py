"""Flows across runs on the fake pipeline and the dry-run gateway: what reruns, how many device runs and model calls."""
import json
import shutil
from collections import Counter

import pytest
import yaml
from testkit.flows.perf_repair.names import APP, CONSCRYPT, GCM, GCM_SLOW, HMAC, SHA

from cryptobench.shared.document.document import read_json
from cryptobench.shared.paths import AppTree, RunTree
from perfrepair import run_dir as rd
from perfrepair.ai.runtime.engine.outbox import active_fingerprint
from perfrepair.app.facts.path_id import path_id
from perfrepair.guide.command import main as guide
from testkit.capture import log_records
from testkit.flows.perf_repair.steps import Keep
from testkit.flows.perf_repair.catalog import real_catalog
from testkit.flows.perf_repair.targets import flow_targets, target

OLD_ITEMS = 4
TLS = "MessageDigest|SHA-256|BundledConscrypt"
pytestmark = pytest.mark.usefixtures("asked_by_model")


def group_by_name(flow):
    return {e["qualified"]: e["group"] for e in read_json(flow.paths.groups)["items"].values()}


def ids_of(flow):
    return {e["qualified"]: n for n, e in read_json(flow.paths.groups)["items"].items()}


def run(flow):
    flow.run()


def delete(*names):
    def remove(flow):
        for name in names:
            path = getattr(flow.paths, name) if name != "outbox" else flow.paths.root / "outbox"
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    return remove


def stale(flow):
    doc = read_json(flow.paths.groups)
    return ("Aaa" in str(doc["items"]), [g["id"] for g in doc["groups"] if not g["members"]],
            sorted(m for m, n in Counter(m for g in doc["groups"] for m in g["members"]).items() if n != 1)
            + sorted({int(n) for n in doc["items"]} - {m for g in doc["groups"] for m in g["members"]}),
            "Aaa" in flow.paths.knowledge.read_text())


# id, the steps (a run, a change of the flow, or a Keep), the read of (flow, kept), its value
UNFILTERED = [
    ("a-first-run-asks-every-item-once", [run],
     lambda f, k: (f.ended("grouping"), f.calls(), f.device_runs(), f.problems()), (("ran", {"items": OLD_ITEMS, "asked": OLD_ITEMS}), OLD_ITEMS, 1, {})),
    ("a-provider-added-asks-only-its-new-items-and-rebuilds-the-groups",
     [run, Keep("groups", group_by_name), Keep("outbox", lambda f: active_fingerprint(f.paths.root)), Keep("ids", ids_of),
      lambda f: f.add_provider(), run],
     lambda f, k: (f.device_runs(), active_fingerprint(f.paths.root), f.calls(), f.ended("grouping"),
                   {q: g for q, g in group_by_name(f).items() if q in k["groups"]},
                   sorted(q for q, g in group_by_name(f).items() if q.endswith("|Aaa") and g),
                   # the new provider sorts first, so old ids moved
                   sum(k["ids"][q] != n for q, n in ids_of(f).items() if q in k["ids"]), f.problems()),
     # AES/GCM and SHA-256 of the new provider; its MD5 is screened out and grouped by code
     lambda k: (2, k["outbox"], OLD_ITEMS + 2, ("ran", {"items": OLD_ITEMS + 2, "asked": 2}), k["groups"],
                ["Cipher|AES/GCM/NoPadding|Aaa", "MessageDigest|MD5|Aaa", "MessageDigest|SHA-256|Aaa"], OLD_ITEMS, {})),
    ("a-provider-removed-leaves-no-stale-entry-and-asks-nothing",
     [lambda f: f.add_provider(), run, Keep("calls", lambda f: f.calls()), lambda f: f.remove_provider(), run],
     lambda f, k: (f.calls() - k["calls"], f.device_runs(), f.ended("grouping")[1]["asked"], stale(f), f.problems()),
     (0, 2, 0, (False, [], [], False), {})),
    ("a-provider-added-back-asks-nothing",
     [lambda f: f.add_provider(), run, Keep("calls", lambda f: f.calls()), Keep("groups", group_by_name), lambda f: f.remove_provider(), run,
      lambda f: f.add_provider(), run],
     lambda f, k: (f.calls() - k["calls"], group_by_name(f)), lambda k: (0, k["groups"])),
    ("knowledge-deleted-runs-anyway", [run, delete("outbox"), run],
     lambda f, k: (f.ended("grouping"), f.calls()), (("ran", {"items": OLD_ITEMS, "asked": OLD_ITEMS}), 2 * OLD_ITEMS)),
    ("derived-files-deleted-are-rebuilt-with-no-call", [run, delete("knowledge", "groups"), run],
     lambda f, k: (f.ended("grouping")[1]["asked"], f.calls(), f.problems()), (0, OLD_ITEMS, {})),
    ("a-deleted-device-yaml-keeps-the-measured-run-redoes-the-rest-and-asks-nothing",
     [run, lambda f: RunTree(f.device).device.unlink(), run],
     lambda f, k: (f.ended("benchmark")[0], f.ended("inbound")[0], f.device_runs(), f.ended("grouping")[0], f.calls(), f.problems()),
     ("reused", "ran", 1, "reused", OLD_ITEMS, {})),
]


def walk(flow, steps):
    kept = {}
    for step in steps:
        if isinstance(step, Keep):
            kept[step.name] = step.read(flow)
        else:
            step(flow)
    return kept


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in UNFILTERED])
def test_flow(flow, steps, read, value):
    kept = walk(flow, steps)
    assert read(flow, kept) == (value(kept) if callable(value) else value)


def excluded(flow):
    return json.loads((flow.root / "excluded.log").read_text().splitlines()[-1])


def used(flow):
    return {u["item"]: u["via"] for u in read_json(RunTree(flow.device).used)["items"]}


def targets(*names, device=False):
    return lambda f: flow_targets(f, *(getattr(f, n) for n in names), device=device)


def benchmarked(flow):
    record, _ = rd.load_device_record(flow.device)
    return record.benchmark


# id, the steps, the read of (flow, kept), its value
FILTERED = [
    ("a-first-target-groups-and-measures-only-what-it-uses", [targets("sha")],
     lambda f, k: (used(f), f.calls(), f.device_runs(), f.ended("grouping"), excluded(f), len(read_json(f.paths.groups)["notUsed"]), f.problems()),
     ({SHA: "site"}, 1, 2, ("ran", {"items": 1, "asked": 1, "notUsed": 3}), sorted([HMAC, GCM, GCM_SLOW]), 3, {})),
    ("nothing-changed-is-no-call-no-device-run-and-grouping-reused",
     [targets("sha"), Keep("groups", lambda f: f.paths.groups.stat().st_mtime_ns), targets("sha")],
     lambda f, k: (f.ended("grouping")[0], f.calls(), f.device_runs(), f.ended("benchmark")[0], f.paths.groups.stat().st_mtime_ns - k["groups"]),
     ("reused", 1, 2, "reused", 0)),
    ("a-new-target-asks-only-its-new-items-and-reruns-no-benchmark-for-a-refused-one", [targets("sha"), targets("sha", "hmac")],
     # the used set grew by an item the preparation refused: a coded gap, no delta and no whole rerun
     lambda f, k: (f.calls(), f.device_runs(), f.ended("benchmark")[0],
                   (lambda c: (c["items"][HMAC], c["totals"]["refused"]))(yaml.safe_load(RunTree(f.device).log.benchmark_coverage.read_text())),
                   f.ended("grouping"), f.problems()),
     (2, 2, "reused", ("refused", 1), ("ran", {"items": 2, "asked": 1, "notUsed": 2}), {})),
    ("a-target-removed-keeps-its-groups-and-rows-and-asks-nothing",
     [targets("sha", "hmac"), Keep("sha", lambda f: group_by_name(f)[SHA]), targets("hmac")],
     lambda f, k: (f.calls(), f.device_runs(), f.ended("benchmark")[0], used(f), group_by_name(f)[SHA],
                   sorted({f"{r['type']}|{r['algorithm']}|{r['provider']}" for r in read_json(RunTree(f.device).rows)["rows"]}),
                   sorted(benchmarked(f)["items"]), f.problems()),
     lambda k: (2, 2, "reused", {HMAC: "site"}, k["sha"], sorted([GCM, GCM_SLOW, SHA]), sorted([SHA, HMAC]), {})),
    ("off-asks-and-measures-every-item", [targets("sha"), lambda f: setattr(f, "filter", False), targets("sha")],
     lambda f, k: (f.calls(), f.device_runs(), excluded(f), RunTree(f.device).used.exists(), "notUsed" in read_json(f.paths.groups),
                   benchmarked(f), f.problems()),
     (OLD_ITEMS, 3, [], False, False, {}, {})),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FILTERED])
def test_filtered(scoped, steps, read, value):
    kept = walk(scoped, steps)
    assert read(scoped, kept) == (value(kept) if callable(value) else value)


def suggestions(flow):
    return yaml.safe_load((RunTree(flow.device).bundled_suggestions).read_text())


def applied(flow):
    return yaml.safe_load((RunTree(flow.device).used_config).read_text())["providers"]["bundled"]


def tls(device=False):
    return lambda f: flow_targets(f, target(f, "tls", SHA, ships=CONSCRYPT) if not (f.tmp / "apps/tls").exists() else f.tmp / "apps/tls",
                                  device=device)


def bundled(**settings):
    return lambda f: setattr(f, "bundled", settings)


def matched(flow):
    doc = suggestions(flow)
    return ([(s["provider"], s["entry"], s.get("applied")) for s in doc["matched"]], [(s["provider"], s["artifact"], s["version"]) for s in doc["blocked"]],
            [s["reason"] for s in doc["blocked"]])


ROW = {"artifact": CONSCRYPT, "create": "org.conscrypt.Conscrypt#newProvider", "alias": "BundledConscrypt"}


def sha_group(flow):
    groups = read_json(flow.paths.groups)
    names = {k: v["qualified"] for k, v in groups["items"].items()}
    members = [{names[str(m)] for m in g["members"]} for g in groups["groups"]]
    sha = next(m for m in members if TLS in m)
    return (sorted({q.rsplit("|", 1)[1] for q in sha} - {"BundledConscrypt"}), used(flow)[TLS],
            sorted({"MessageDigest|MD5|BundledConscrypt", "Cipher|AES/GCM/NoPadding|BundledConscrypt"} - set(excluded(flow))), TLS in excluded(flow))


def ignored(step):
    """step run, read as the device.bundled settings its invalid_ignored lines name."""
    def run(flow):
        with log_records("lines") as lines:
            step(flow)
        return {m.split(" ")[1] for m in lines if m.startswith("invalid_ignored: device.bundled.")}
    return run


# id, the steps, the read of (flow, kept), its value
BUNDLED = [
    ("stop-halts-before-the-benchmark-naming-each-provider", [lambda f: setattr(f, "stops", {"bundled_missing": "stop"}), targets("sha")],
     lambda f, k: (f.device_runs(), RunTree(f.device).used_config.exists(), f.found("bundled_missing")), (1, False, [("bundled", "stop", ["BC"])])),
    ("warn-logs-and-the-run-goes-on", [targets("sha")],
     lambda f, k: (f.found("bundled_missing"), f.device_runs(), RunTree(f.device).bundled_suggestions.exists(), f.problems()),
     ([("bundled", "warn", ["BC"])], 2, False, {})),
    *((f"a-bad-value-{value}-warns-and-takes-the-default", [bundled(fromApps=value), Keep("ignored", ignored(targets("sha")))],
       lambda f, k: (k["ignored"], f.found("bundled_missing"), f.device_runs(), RunTree(f.device).bundled_suggestions.exists()),
       ({"device.bundled.fromApps"}, [("bundled", "warn", ["BC"])], 2, False))
      for value in ("always", 1)),
    ("suggest-writes-the-matched-the-blocked-and-applies-nothing", [bundled(fromApps="suggest"), tls()],
     lambda f, k: (matched(f), applied(f), f.problems()),
     (([("Conscrypt", ROW, False)], [("BC", "org.bouncycastle:bcprov-jdk18on", "1.78")], ["harness duplicate_name: the provider registers Cipher.AES and the alias RIJNDAEL for it; to be fixed in the harness"]), [], {})),
    ("apply-builds-the-matched-row-in-and-a-second-run-reuses-it",
     [bundled(fromApps="apply"), tls(True), Keep("first", lambda f: (applied(f), f.found("bundled_missing"), f.device_runs(),
                                                                     suggestions(f)["counts"]["applied"], f.problems())), tls(True)],
     # the blocked BC is listed, never built in, so it is still missing; three runs: the first probe finds the apps, the second holds
     # the applied provider, then the benchmark
     lambda f, k: (k["first"], f.device_runs(), f.ended("probe")[0], f.ended("benchmark")[0]),
     (([ROW], [("bundled", "warn", ["BC"])], 3, 1, {}), 3, "reused", "reused")),
    ("apply-turned-off-reruns-the-benchmark-on-the-base-set", [bundled(fromApps="apply"), tls(True), bundled(), tls(True)],
     # the kept probe still holds the provider: probed again without it, then measured
     lambda f, k: (f.device_runs(), applied(f), f.ended("benchmark")[0], rd.load_device_record(f.device)[0].bundled, RunTree(f.device).bundled_config.exists()),
     (5, [], "ran", {}, False)),
    ("apply-measures-only-the-algorithms-the-sites-name-and-groups-them-with-the-platform", [real_catalog, bundled(fromApps="apply"), tls(True)],
     lambda f, k: sha_group(f), (["Fast"], "group", [], False)),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in BUNDLED])
def test_bundled(scoped, steps, read, value):
    assert read(scoped, walk(scoped, steps)) == value


def boot(root):
    (root / "src/main/java/demo/Boot.java").write_text(
        "package demo;\n\nimport java.security.Security;\nimport org.conscrypt.Conscrypt;\n\nclass Boot {\n"
        "    void boot() { Security.insertProviderAt(Conscrypt.newProvider(), 1); }\n}\n")


@pytest.mark.parametrize("registers, current, offered", [(False, "MessageDigest|SHA-256|Fast", TLS), (True, TLS, "MessageDigest|SHA-256|Fast")],
                         ids=["the-platform-site-offers-the-shipped-provider", "a-registered-provider-site-offers-the-platform"])
def test_a_shipped_provider_is_a_provider_path_in_both_directions(scoped, monkeypatch, registers, current, offered):
    real_catalog(scoped)
    scoped.bundled = {"fromApps": "apply"}
    root = target(scoped, "tls", SHA, ships=CONSCRYPT)
    if registers:
        boot(root)
    flow_targets(scoped, root, device=True)
    doc = read_json(AppTree(scoped.device, path_id(root)).dossiers)
    [d] = [d for d in doc["dossiers"] if d["current"].startswith("MessageDigest|SHA-256|")]
    assert (d["current"], {o["item"]: (o["track"], o["needsReview"]) for o in d["options"]}[offered]) == (
        current, ("provider_path", ["resolved_by_order"]))


def stage(flow, *flags):
    path = flow.settings()
    document = yaml.safe_load(path.read_text())
    document["apps"] = {"targets": [str(flow.sha)], "perfMode": ["latency", "throughput"]}
    path.write_text(yaml.safe_dump(document))
    outcome = flow.tmp / "outcome.json"
    code = guide(["--agent", "dry-run", "--perfrepair-config", str(path), "--config", str(flow.global_yaml), "--outcome", str(outcome), *flags])
    return code, json.loads(outcome.read_text())


def first_stage(f, *more):
    return stage(f, "--results-root", str(f.root), "--stop-after-device", *more)


# id, the knobs of the fake pipeline, the stages run (each its outcome), the read of (flow, outcomes), its value
STAGES = [
    ("stop-after-device-measures-once-and-asks-no-model", {}, [lambda f: first_stage(f, "--run-id", "one")],
     lambda f, o: (o[0][0], f.device_runs(), f.calls(), [e["step"] for e in f.events() if e["stage"] == "guide" and e["step"] in ("grouping", "targets", "app")],
                   o[0][1], f.paths.groups.exists()),
     lambda f: (0, 2, 0, [], {"schemaVersion": 1, "exit": 0, "code": None, "detail": "", "device": str(f.device), "run": "one", "deviceDone": True}, False)),
    ("the-named-folder-after-it-groups-and-runs-the-apps-with-no-second-benchmark", {},
     [lambda f: first_stage(f, "--run-id", "one"), lambda f: stage(f, "--device-results", str(f.device), "--run-id", "one", "--on-existing", "resume")],
     lambda f, o: (f.device_runs(), f.calls(), f.paths.groups.is_file(), f.ended("grouping")[0], f.ended("app", stage="guide")[0],
                   o[1][1]["device"], o[1][1]["run"], o[1][1]["exit"] - o[1][0]),
     lambda f: (2, 1, True, "ran", "ok", str(f.device), "one", 0)),
    ("a-failed-device-stage-gives-its-code", {"interrupt": True}, [lambda f: first_stage(f)],
     lambda f, o: (o[0][0], o[0][1]["exit"], o[0][1]["code"]), lambda f: (1, 1, "pipeline_failed")),
]


@pytest.mark.parametrize("knobs, stages, read, value", [pytest.param(*row[1:], id=row[0]) for row in STAGES])
def test_stage(scoped, fake_pipeline, knobs, stages, read, value):
    fake_pipeline(**knobs)
    assert read(scoped, [s(scoped) for s in stages]) == value(scoped)


def test_a_bad_run_id_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as e:
        guide(["--app", str(APP), "--agent", "dry-run", "--run-id", "a/b"])
    assert e.value.code == 2 and "--run-id" in capsys.readouterr().err
