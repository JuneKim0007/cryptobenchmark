"""A pipeline.py stand-in: the suite's file stem picks what it does (fails, killed, hungup, levels, deaf, sleeps, skipped); it prints
ANDROID_SERIAL, its mode and CRYPTOBENCH_SUPPRESS_ERRORS like a run's lines."""
import os, pathlib, signal, sys, time

args = sys.argv[1:]
config = pathlib.Path(args[args.index("--config") + 1])
# deaf before anything else runs, so a stop that comes early still meets SIG_IGN
if "/deaf.yaml" in config.read_text():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)

import yaml  # noqa: E402

results = pathlib.Path(args[args.index("--results") + 1])
suite = pathlib.Path(yaml.safe_load(config.read_text())["selection"]["testSet"]).stem
mode = "--device" if "--device" in args else "--bench"
# levels: a run that fails before its first line of its own, logging every level
if suite == "levels":
    from cryptobench.shared.log.crypto_log import process_log
    from cryptobench.shared.log.flags import LogParser
    LogParser().parse_args([])
    process_log.crypto_log(10, None, "probing")
    process_log.crypto_log(30, "plan_not_pulled", "x")
    sys.exit(1)
print(f"config:    {config}")
print(f"serial:    {os.environ.get('ANDROID_SERIAL', '-')} {mode} {'--per-suite' in args}", flush=True)
print(f"suppress:  {os.environ.get('CRYPTOBENCH_SUPPRESS_ERRORS', '-')}", flush=True)
if suite == "fails":
    print("error: device_lost: adb shell: error: closed", file=sys.stderr)
    sys.exit(1)
if suite == "killed":
    os.kill(os.getpid(), signal.SIGKILL)
if suite == "hungup":
    sys.exit(128 + signal.SIGHUP)
if suite == "deaf":
    time.sleep(60)
if suite == "sleeps":
    def stopped(*_):
        print("error: interrupted: stopped by SIGTERM", file=sys.stderr, flush=True)
        sys.exit(130)
    signal.signal(signal.SIGTERM, stopped)
    time.sleep(60)
folder = results / f"dev-{os.environ.get('ANDROID_SERIAL', 'host')}" / suite
print(f"results:   {folder}")
if suite == "skipped":
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.yaml").write_text(yaml.safe_dump({"schemaVersion": 1, "problems": [
        "case_skipped: k: keystore_unsupported", "all_cases_skipped: every case of CryptoBenchmark is a coded preparation skip: 1 cases, listed in skipped.yaml"]}))
