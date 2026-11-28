# Device runs

## Calls
- `docs/run.md` : prerequisites, `apps/benchmark-runner/pipeline.py` flags, device requirements
- `docs/device-session.md` : the device session: passes, a process per case, temperature, warm-up
- `docs/results.md` : results/ layout, manifest.yaml, clocks.yaml, facts.yaml
- `docs/energy.md` : capture modes, rail pre-flight, joules output
- `apps/benchmark/modules/android/docs/index.md` : instrumentation harness and device plan
- `apps/benchmark/modules/settings/docs/index.md` : `cpu` and `energy` harness keys and device support

## Rules
- entry: run device work through `python3 apps/benchmark-runner/pipeline.py --device`; never drive the adb steps of `lib/cryptobench/cryptobench/shared/device/adb.py` by hand.
- sdk: set `ANDROID_HOME` before a device run; `adb get-state` must report `device`.
- serial: with several devices attached, set `ANDROID_SERIAL` to one.
- root: a device run needs no root; never require it in code or scripts.
- discovery: `--device` probes the attached device; never combine it with `--discovery reuse`.
- suppress-errors: pass `--suppress-errors EMULATOR,UNLOCKED` only on an emulator or a device with unlocked clocks; a `--session` sets `EMULATOR` per target from its kind.
- suppress-errors: never compare numbers from a suppressed run with a locked device's.
- clocks: read `cpuLocked` in `results/<device_id>/manifest.yaml` before comparing two device runs.
- pinning: request a core through `harness.cpu` (`core: <index>|big`, `required`) in `config/`, never in code.
- pinning: a pinned run needs `libaffinity.so` in the installed release APK; check `pinning` in `discovery/facts.yaml`.
- pinning: report a pinned run as pinned, never as core-isolated; pinning restricts the measuring thread only.
- energy: set `harness.energy.capture` only for `--device` runs; pass `--energy-python` an interpreter with `apps/benchmark-runner/energy/requirements.txt` installed, plus `apps/benchmark-runner/energy/requirements-manafa.txt` for `harness.energy.source: manafa`.
- energy: start no Perfetto session by hand during a run; the runner stops every `perfetto` and `tracebox` process at the plan push, before each timed process, each idle or busy reading and each energy case, keeping only its own running session.
