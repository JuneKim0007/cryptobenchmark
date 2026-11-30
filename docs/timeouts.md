# Timeouts

Every host subprocess runs under a ceiling from `lib/cryptobench/cryptobench/shared/device/timeouts.py`; past it the process is killed and the run stops with `error: timeout: <step> ran past <s> s: <command>`. A ceiling only catches a hang: each is several times the longest real step, and none is a setting.

| step | ceiling | covers | why this value |
|---|---|---|---|
| `adb` | 10 min | one adb command: shell, push, pull, AOT compile, Perfetto pre-flight | a pull of every case's Perfetto trace is the longest; `cmd package compile` takes under a minute |
| `state` | 30 s | `adb get-state` while a lost device is waited for, and a listing's `adb shell getprop`; expiry is no answer (a wait polls again, the listing row is not ready) | one adb server round trip |
| `features` | 30 s | a listing's `adb shell pm list features`; expiry is that row's `form_unknown` note, not an error ([devices.md](devices.md#listing)) | one package-manager call; a listing waits on it per ready transport |
| `install` | 60 min | root Gradle `installRelease` and `installReleaseAndroidTest` | a cold build with dependency download takes minutes |
| `case` | 60 min | one case's `am instrument` | one case measures for about a minute |
| `instrument` | 12 h | one `am instrument`: `CryptoBenchmark`'s case listing and warm-up, `DeviceProbe`, `EnergyDryBenchmark`, `InteropCheck` | `EnergyDryBenchmark` and `InteropCheck` hold every case of the test set in one process |
| `gradle` | 4 h | a `tools/` Gradle run: probe, configure, host measure, convert, merge | the host measure of the full test set is the longest |
| `compile` | 30 min | `--harness` scope compile | one compile of the android test sources |
| `energy` | 2 h | `apps/benchmark-runner/energy` (`energy.py`, `preflight.py`), manafa's pre-flight and answer | the trace processor loads one trace per case |
| `analysis` | 30 min | `analyze.py`, `charts.py` | seconds in practice |

- An energy step past its ceiling is `energy_failed: timeout: ...` and the run goes on ([energy.md](energy.md#outputs)).
- Analysis runs `analyze.py`, `run_counts.py`, `credibility.py` and `charts.py` ([tools.md](tools.md#chartspy)), each on its own, between `analysis_started: <n> cases from <benchmark.json>, <m> processes` and `analysis_ended: <k> of 4 scripts ok[; failed: ...]; wrote <dir>`; each failure is its own `notice: charts_failed: <script>: <reason>`, kept in the manifest's problems; the benchmark and manifest stay and the run succeeds.
