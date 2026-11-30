"""The one fake pipeline.py: --identify, --probe, --bench, --device, --interop, --harness, each knob a FAKE_* variable.
A run is one line in <root>/runs.log and its selection.exclude one in excluded.log.
The device folder is the recorded test-api36 results (FAKE_DEVICE_ID names it), each providers.bundled entry adding a provider named by its
alias or `create`, of the same primitives and MD5, measured like Fast; FAKE_INTERRUPT=1 fails after the old manifest is gone;
FAKE_VARIANTS=1 writes every case twice, `<id>_fixed` (Fast's runs times FIXED_SCALE) and `<id>_notFixed`, as the benchmark does, retried ids too;
FAKE_SELECT=1 keeps only the cases the config's test set and excludes select; FAKE_HEAL=1 also measures the recorded lost case;
FAKE_SCALE=<n> multiplies every timeNs run (anchors drift); FAKE_RENAME_CASES=1 renames every case but the healed one (no shared case); FAKE_FINGERPRINT=<text> is the runtime's build fingerprint;
FAKE_METRICS=1 plans every case with TIME and ALLOCATION; FAKE_FILL=1 gives a case without allocationCount another case's;
--interop answers each planned pair `pass`, or the result FAKE_INTEROP=<result>:<provider>,... names for a member's provider,
one line in <root>/interop.log, the benchmark files untouched; effective.yaml's generatedFrom.layers is --config as :config records a file
without layers.
--harness: every harness scope compiled and interop passed; --identify names FAKE_HARNESS and FAKE_CODE's timed digest.
FAKE_EXIT=<n> fails a run or a harness with that exit (0: success), FAKE_FAIL_APP=<app> only that app's harness.
FAKE_BARE=1 is a runner without --identify (argparse exits 2) whose run writes <results>/argv.json, prints 60 lines and a bare manifest;
FAKE_RECORDED=<folder> is the recorded device a copy of this root outside the kit reads.
FAKE_HANG=1 then holds the output pipe in a grandchild, FAKE_NO_MANIFEST=1 writes none."""
import argparse, fnmatch, hashlib, json, os, pathlib, shutil, sys

import yaml

# the kit sits at <repo>/tests/testkit/fakes/pipeline_root; a copy elsewhere names its recorded folder with FAKE_RECORDED
RECORDED = pathlib.Path(os.environ.get("FAKE_RECORDED") or pathlib.Path(__file__).resolve().parents[6] / "apps/perf-repair/tests/fixtures/results/test-api36-00000000")
EXIT = int(os.environ.get("FAKE_EXIT") or "0")
DEVICE_ID = os.environ.get("FAKE_DEVICE_ID", "fake-api36-00000000")

parser = argparse.ArgumentParser()
parser.add_argument("--config")
parser.add_argument("--results")
parser.add_argument("--discovery")
parser.add_argument("--interop")
parser.add_argument("--harness")
for flag in ("--bench", "--device", "--probe", "--identify"):
    parser.add_argument(flag, action="store_true")
options = parser.parse_args()
if os.environ.get("FAKE_BARE"):
    if options.identify:
        parser.error("unrecognized arguments: --identify")
    root = pathlib.Path(options.results)
    root.mkdir(parents=True, exist_ok=True)
    (root / "argv.json").write_text(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "env": sorted(os.environ)}))
    for n in range(60):
        print(f"line {n}")
    if os.environ.get("FAKE_HANG"):
        # a grandchild holding the output pipe, as gradle or adb would
        import subprocess, time
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        sys.stdout.flush()
        time.sleep(60)
    if EXIT:
        print("error: fake failure", file=sys.stderr)
        sys.exit(EXIT)
    if not os.environ.get("FAKE_NO_MANIFEST"):
        folder = root / DEVICE_ID
        folder.mkdir(exist_ok=True)
        (folder / "manifest.yaml").write_text(f"schemaVersion: 1\nmode: {'device' if options.device else 'host'}\nconfig: {options.config}\n")
        print(f"wrote:     {folder / 'manifest.yaml'}")
    sys.exit(0)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


document = (yaml.safe_load(pathlib.Path(options.config).read_text()) if options.config else None) or {}
shipped = (document.get("providers") or {}).pop("bundled", None) or []
inputs = {"bundled": digest(shipped), "config": digest(document)}
code = {"timed": os.environ.get("FAKE_CODE", "fake-timed"), "runner": "fake-runner"}
if options.identify:
    print("identity:  " + json.dumps({"deviceId": DEVICE_ID, "mode": "device" if options.device else "host",
                                      "config": options.config, "inputs": inputs,
                                      "harness": os.environ.get("FAKE_HARNESS", "fake-harness"), "code": code}))
    sys.exit(0)
if options.harness:
    harness = yaml.safe_load(pathlib.Path(options.harness).read_text())
    if EXIT or os.environ.get("FAKE_FAIL_APP") == harness["app"]:
        print("error: no_scope_compiled: every scope is not_compilable", file=sys.stderr)
        sys.exit(EXIT or 1)
    checked = pathlib.Path(options.harness).resolve().parent / "checked"
    (checked / "scoped").mkdir(parents=True, exist_ok=True)
    records = [{"id": s["id"], "function": s["function"], "language": s["language"], "current": s["current"],
                "option": s["option"], "inputs": s["inputs"], "status": "checked",
                "interop": {"check": "same_output", "result": "passed"}} for s in harness["scopes"]]
    (checked / "scoped" / "scoped-plan.yaml").write_text(yaml.safe_dump({"schemaVersion": 1, "app": harness["app"], "scopes": records}))
    (checked / "manifest.yaml").write_text("schemaVersion: 1\nmode: device\n")
    print(f"wrote:     {checked / 'manifest.yaml'}")
    sys.exit(0)
if EXIT:
    print("error: fake failure", file=sys.stderr)
    sys.exit(EXIT)

root = pathlib.Path(options.results)


def interop(plan_path):
    """What InteropFile writes for the plan; the run's other files stay."""
    rules = dict(reversed(r.split(":", 1)) for r in os.environ.get("FAKE_INTEROP", "").split(",") if r)
    rows = []
    for p in (yaml.safe_load(pathlib.Path(plan_path).read_text()) or {}).get("pairs") or []:
        result = next((rules[m["provider"]] for m in (p["a"], p["b"]) if m["provider"] in rules), "pass")
        rows.append({**p, "result": result, "mode": "produce_consume", "directions": {"aToB": result, "bToA": "pass"},
                     "reason": "" if result == "pass" else f"aToB: {result} by FAKE_INTEROP"})
    folder = root / DEVICE_ID
    (folder / "interop").mkdir(exist_ok=True)
    shutil.copyfile(plan_path, folder / "interop" / "interop_plan.yaml")
    (folder / "interop" / "interop.yaml").write_text(yaml.safe_dump({"schemaVersion": 1, "pairs": rows}, sort_keys=False))
    manifest = yaml.safe_load((folder / "manifest.yaml").read_text())
    manifest["files"].update(interopPlan="interop/interop_plan.yaml", interop="interop/interop.yaml")
    (folder / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    with open(root / "interop.log", "a") as log:
        log.write(f"{len(rows)}\n")
    print(f"wrote:     {folder / 'manifest.yaml'}")


if options.interop:
    interop(options.interop)
    sys.exit(0)
with open(root / "runs.log", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\n")
excluded = sorted(f"{r['type']}|{r['name']}|{r['provider']}" for r in (document.get("selection") or {}).get("exclude") or [])
with open(root / "excluded.log", "a") as log:
    log.write(json.dumps(excluded) + "\n")
folder = root / DEVICE_ID
(folder / "manifest.yaml").unlink(missing_ok=True)
if os.environ.get("FAKE_INTERRUPT"):
    print("error: interrupted", file=sys.stderr)
    sys.exit(1)
for item in RECORDED.iterdir():
    if item.name != "manifest.yaml":
        target = folder / item.name
        shutil.copytree(item, target, dirs_exist_ok=True) if item.is_dir() else shutil.copy(item, target)
manifest = yaml.safe_load((RECORDED / "manifest.yaml").read_text())
ADDED = (("Cipher", "AES/GCM/NoPadding"), ("MessageDigest", "SHA-256"), ("MessageDigest", "MD5"))
probe_path, trial_path = folder / manifest["files"]["probe"], folder / manifest["files"]["trial"]
probe, trial = yaml.safe_load(probe_path.read_text()), yaml.safe_load(trial_path.read_text())
for n, entry in enumerate(shipped):
    name = entry.get("alias") or entry["create"]
    services = [{"type": t, "algorithm": a, "className": f"{name}.{i}"} for i, (t, a) in enumerate(ADDED)]
    probe["providers"].append({"name": name, "version": "1", "precedence": 3 + n, "origin": "bundled",
                               "artifact": entry["artifact"],
                               "services": services})
    trial["services"] += [{"provider": name, "type": t, "algorithm": a, "instantiates": True,
                           "defaultRun": {"works": True, "inputSize": 1024}} for t, a in ADDED]
bench_path = folder / "benchmark" / "benchmark.json"
bench = json.loads(bench_path.read_text())
for entry in shipped:
    name = entry.get("alias") or entry["create"]
    bench["cases"] += [{**c, "id": f"{c['id']}_{name}", "provider": name} for c in list(bench["cases"])
                       if (c["type"], c["algorithm"]) in ADDED and c["provider"] == "Fast"]


def _matches(rule, case):
    name = rule.get("name")
    return (rule.get("provider") in (None, case["provider"]) and rule.get("type") in (None, case["type"])
            and (name is None or fnmatch.fnmatch(case["algorithm"].upper(), name.upper())))


def selected(cases):
    """The real selection's outcome for these fixture names: included by the test set, excluded by neither list."""
    named = pathlib.Path((document.get("selection") or {}).get("testSet", ""))
    path = named if named.is_absolute() else pathlib.Path(options.config).parent / named
    test_set = yaml.safe_load(path.read_text()) or {}
    excludes = (test_set.get("exclude") or []) + ((document.get("selection") or {}).get("exclude") or [])
    include = test_set.get("include") or []
    return [c for c in cases if (not include or any(_matches(r, c) for r in include)) and not any(_matches(r, c) for r in excludes)]


if os.environ.get("FAKE_HEAL"):
    bench["cases"] += [{**c, "id": "d_slow", "provider": "Slow"} for c in list(bench["cases"]) if c["id"] == "d_fast"]
if os.environ.get("FAKE_SCALE"):
    for c in bench["cases"]:
        c["metrics"]["timeNs"]["runs"] = [r * float(os.environ["FAKE_SCALE"]) for r in c["metrics"]["timeNs"]["runs"]]
if os.environ.get("FAKE_FINGERPRINT"):
    bench["runtime"]["fingerprint"] = os.environ["FAKE_FINGERPRINT"]
if os.environ.get("FAKE_RENAME_CASES"):
    bench["cases"] = [{**c, "id": c["id"] if c["id"] == "d_slow" else c["id"] + "_override"} for c in bench["cases"]]
if os.environ.get("FAKE_SELECT"):
    bench["cases"] = selected(bench["cases"])
if os.environ.get("FAKE_FILL"):
    runs = next(c["metrics"]["allocationCount"] for c in bench["cases"] if "allocationCount" in c["metrics"])
    for c in bench["cases"]:
        c["metrics"].setdefault("allocationCount", runs)
FIXED_SCALE = 4
PER_CALL = {"fixed": "initAndOperation", "notFixed": "getInstanceInitAndOperation"}


def scaled(case):
    metrics = {k: {**v, "runs": [r * FIXED_SCALE for r in v["runs"]]} if k == "timeNs" and case["provider"] == "Fast" else v
               for k, v in case["metrics"].items()}
    return {**case, "metrics": metrics}


def both(case, variant):
    out = {**case, "id": f"{case['id']}_{variant}", "variant": variant}
    return scaled(out) if variant == "fixed" else out


if os.environ.get("FAKE_VARIANTS"):
    bench["cases"] = [both(c, v) for c in bench["cases"] for v in ("fixed", "notFixed")]
bench_path.write_text(json.dumps(bench))
effective_path = folder / manifest["files"]["effective"]
effective = yaml.safe_load(effective_path.read_text())
config_file = pathlib.Path(options.config)
effective["generatedFrom"] = {**effective["generatedFrom"], "global": config_file.name,
                              "layers": [{"path": config_file.name, "sha256": hashlib.sha256(config_file.read_bytes()).hexdigest()}]}
effective_path.write_text(yaml.safe_dump(effective, sort_keys=False))
prepared_path = folder / "preparation" / "prepared.yaml"
prepared = yaml.safe_load(prepared_path.read_text())
for entry in shipped:
    name = entry.get("alias") or entry["create"]
    prepared["cases"] += [{**c, "id": f"{c['id']}_{name}", "provider": name} for c in list(prepared["cases"])
                          if (c["type"], c["algorithm"]) in ADDED and c["provider"] == "Fast"]
if os.environ.get("FAKE_VARIANTS"):
    prepared["cases"] = [{**c, "id": f"{c['id']}_{v}", "variant": v, "perCall": PER_CALL[v]}
                         for c in prepared["cases"] for v in ("fixed", "notFixed")]
if os.environ.get("FAKE_SELECT"):
    prepared["cases"] = selected(prepared["cases"])
if os.environ.get("FAKE_METRICS"):
    prepared["cases"] = [{**c, "metrics": ["TIME", "ALLOCATION"]} for c in prepared["cases"]]
prepared_path.write_text(yaml.safe_dump(prepared, sort_keys=False))
probe_path.write_text(yaml.safe_dump(probe, sort_keys=False))
trial_path.write_text(yaml.safe_dump(trial, sort_keys=False))
if os.environ.get("FAKE_VARIANTS"):
    manifest["retried"] = [f"{c}_{v}" for c in manifest.get("retried") or [] for v in ("fixed", "notFixed")]
manifest.update(deviceId=DEVICE_ID, mode="device" if options.device else "host", config=options.config, inputs=inputs,
                run={"code": code, "run": document.get("run") or {}, "selection": digest(document.get("selection")), "suppressErrors": []})
if os.environ.get("FAKE_FINGERPRINT"):
    manifest["runtime"] = {**manifest["runtime"], "fingerprint": os.environ["FAKE_FINGERPRINT"]}
if options.probe:
    manifest["files"] = {k: manifest["files"][k] for k in ("probe", "trial", "inventory", "effective")}
    manifest["counts"] = {}
(folder / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False))
print(f"wrote:     {folder / 'manifest.yaml'}")
