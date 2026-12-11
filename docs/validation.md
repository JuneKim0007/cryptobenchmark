# Validation

## Case rules

Every pulled `cases/<id>.json` is held against one rules table (`lib/cryptobench/cryptobench/stages/measurement/validation/rules.py`), in order, up to the first `fail`; the expectation is the run record's run block (`validation/expectation.py`), never the live config.

| code | severity | condition |
|---|---|---|
| `no_data` | fail | no `benchmarkData.json` after a passing launch |
| `result_mismatch` | fail | `benchmarks[0].name`, without the error ids androidx prefixes (`EMULATOR_`), is not `measure[<id>]` (another case's result, none, unreadable) |
| `miscalibrated` | fail | a sample under 1 ms: androidx's calls per sample collapsed after a stalled warm-up |
| `sample_count` | fail | `timeNs.runs` is not the samples the launch asked for (the energy pass: the case's `energy-samples.yaml` count, its relaunch's else its first launch's; the single pass: the case's `harness.iterations` in `prepared.yaml`, unchecked when none) |
| `warmup_near_cap` | note | `warmupIterations` × the median sample ≥ 6 s (`WARMUP_NEAR_CAP_S`): the warm-up probably ended at androidx's 8 s limit instead of settling; printed `note: warmup_near_cap: ...` |

- A fail: the attempt's file moves to `rejected/<UTC>/[<pass>/]process-<n>/<id>.json` beside `why.yaml` (`schemaVersion`, `case`, `run`, `attempt`, `findings`), the line is `case_failed: <id>: rule: <code>: <detail>`, and the case is retried as a failed launch (`launchRetries`); the main tree holds only files that passed.
- Every launch again is one `{case, attempt, code}` in the process's `relaunched` of its block record: a fail's code, a failed launch's class code (`crash`, `launch_timeout`, `test_failed`, `timeout`, `hook_failed`), `device_lost`, `temperature_discarded`, `clock_capped`, `short_window`.
- What bounds each launch again (`lib/cryptobench/cryptobench/stages/measurement/session/launch.py`, spent by `Budget` per bound, never by a fail's code): `temperature_discarded` and `clock_capped` share the gate's `discardLimit`; `short_window` one relaunch, outside `launchRetries`, a still-short window kept with `shortWindow`; `device_lost` the reconnect wait, and 3 losses of one case in a row stop the run (`device_unstable`); any other fail or failed launch `launchRetries`, a code equal to a row's included. A fail found after the hooks closed, or a case given up, is absent ([Absent cells](#absent-cells)).
- An attempt that ends hot (`temperature_discarded`), starts or ends with a core capped (`clock_capped`) or ends unreadable (`temperature_unreadable`), or loses the device (`device_lost`), moves to `rejected/` the same way, its `why.yaml` holding one finding with that code; `why.yaml` alone when no file was pulled.

## Run rules

`check_run` holds one run (a process folder) against `check_case` for every case it kept a file of, then the run rows; the single pass's expected samples come from `preparation/prepared.yaml` once the process pulled it. A host run keeps no per-case files: its `order.txt` has no `cases/` beside it, so only `files_differ` applies.

| code | severity | condition |
|---|---|---|
| `plan_missing` | fail | `preparation/prepared.yaml` missing or unreadable: the run fails without a case, its detail the read error (`missing_file: ...`); never read as an empty plan |
| `case_missing` | fail | a case of `order.txt` with no `cases/<id>.json` and no entry in the run's `failed` |
| `case_extra` | note | a `cases/*.json` the run did not launch |
| `files_differ` | fail | a file missing, added or changed against the block record's `files`; the case named when the file is `cases/<id>.json` |
| `short_window` | note | energy pass only: `energy-samples.yaml` flags the case `shortWindow` (kept below `minWindowSeconds` after its relaunch) |
| the case's own code | fail | a case of the run's `failed` that is not a skip: it gave up (`launchRetries` or `discardLimit` spent), e.g. `temperature_discard_limit`, `crash`; detail `<class>: <detail>` |
| `temperature_discarded` | fail | after the hooks: a gated run (`thermal.json` `gate` not null) whose case's end reading on the gate's `sensors` is at or above its `kept`; an unreadable `thermal.json` fails the run without a case |
| `clock_capped` | fail | after the hooks: a gated run whose `clocks.yaml` `cases` reading of the case has a capped core at its start or end; an unreadable `clocks.yaml` fails the run without a case |
| `clocks_unrecorded` | note | after the hooks: a gated run whose `clocks.yaml` holds no reading of a kept case; no case named, the caps not judged |
| `energy_case_invalid` | fail | after the hooks, a pass that keeps the energy capture: `energy.json` gives the case `valid: false`, its `invalid` reasons the detail; `judge()` in `apps/benchmark-runner/energy/energy.py` is the one place validity is decided |
| `energy_failed` | fail | after the hooks, a pass that keeps the energy capture: a case `prepared.yaml` gives an energy capture has no `energy.json` entry (`no energy.json`, `energy.json unreadable: ...`, `no entry in energy.json`) |
| `not_converted` | fail | after the hooks: a case with a kept `cases/<id>.json` the run's `benchmark.json` holds no row of (`ConvertKt`'s `not_in_plan`, `no_metrics` or `not_converted` line says why); an unreadable `benchmark.json` fails the run without a case |

| when | what runs | on a fail |
|---|---|---|
| a process's end, its plan pulled, its hooks still open | `check_run` without a record and without the after-hooks rows | each case a fail names, but one it gave up, moves to `rejected/` and is launched once more in the process (one `relaunched` entry, its code the fail's; printed `case:      <id> launched again (<code>) ok`), then `benchmarkData.json` is merged again |
| a run's end, its hooks closed, before its record | `check_run` per run, recorded in the record's `processes[].findings` and `validation.yaml` | the kept cases an after-hooks row fails are measured again once in the run's folder (a process of those cases, as a rerun's redo), the entry then rechecked; after the end idle reading an energy run's entry is checked again over its final `energy.json` ([energy.md](energy.md#outputs)); a case still wrong, or given up, stays absent |

## Absent cells

A planned case of a run (pass, run, case) with no valid measurement under the current rules is absent, the same as one never measured: a fail of `check_run` naming the case, a case given up, every case of a run never recorded or not kept. A run is complete when no cell is absent (`lib/cryptobench/cryptobench/stages/measurement/validation/absent.py`); a run that reaches its end with an absent cell is finished, not complete: its manifest lists `absent: [{pass, run, case, code, reruns}]` from `resume.unfilled` ([results.md](results.md#manifestyaml)), printed `warning: run_incomplete: <n> absent cells (<pass>: <k>, ...), listed in manifest.yaml absent; a rerun with the same identity measures them`, ending `; <m> still absent after earlier reruns, up to <r>` when a cell's `reruns` is above 0.

- A rerun of a stopped run checks every kept run under the current rules ([results.md](results.md#resuming-a-stopped-run)) and measures its absent cases again in the kept run's folder, its process pushing the kept `preparation/prepared.yaml` and `skipped.yaml` to the device in place of a listing (a listing writes every entry unprepared, which the plan pull would bring over the kept plan; a case launch edits only its own entry), the host's `preparation/` never removed; a rule whose readings a kept run's files lack notes it (`clocks_unrecorded`), never guesses.
- Measured again in its folder (a run's end or a rerun): the cases' files move to `rejected/` and they launch again in the run's folder; `thermal.json`, `clocks.yaml`, `cpu-pins.yaml` and `energy-samples.yaml` keep the other cases' entries; a redo that fails or is stopped renames the run's files back from a copy beside the pass folder (`.redo-<run>.*`, traces hard-linked), so the run stays what its record names; the copy holds `.backup-complete` once the backup finished; a copy a redo left (a second stop in the restore, a killed run, a removal that failed after a redo that succeeded, which keeps its result and prints the warning at once) stays and every later run of the pass prints `warning: redo_copy_left: <copy>: ...`, naming it complete or incomplete by that marker; the run is converted again and its block record entry rewritten with the new `problems` (the replaced cases' `case_failed` lines and the energy lines of the cases judged anew swapped, in the manifest's too), `relaunched`, `failed` (the replaced cases' entries removed), `findings`, `files`.
- An energy run measured again in its folder keeps its rails traces and records its own session beside them (`traces/rails-<n>.pftrace`), removes the Jetpack traces of the cases it launches again, and reads `energy.py` over the cases this run launched there and this run's rails sessions, each case's window cut from the session whose samples span it (`covering`); the cases an earlier run measured keep their `measured` entries, every `dry` entry is the new dry pass's (over the `energy-dry.yaml` and `dry.pftrace` it rewrote), and a file whose kept entries carry another `idleBaseline` label than this run's says `mixed` (the labels are compared, not the idle readings).
- Planned cases: a run not kept holds the kept runs' cases, else `prepared.yaml`'s; without a readable `prepared.yaml`, its own `order.txt`; with neither, the listing (audit, manifest `absent:`) stops on the plan's `missing_file` line, never an empty list.
- Order: never-recorded runs and runs holding a cell without a measurement (given up, missing) first, in run order; then runs whose absent cells a rule marks wrong. Inside a run, its cases launch in its `order.txt` (its seeded shuffle); a kept run whose fail names a case outside it is not kept (`block_unverified`), and a redo naming one stops the run `order_mismatch: <ids>: not in <order.txt>; ...`.
- Bounds: a run's end measures its wrong cases again once; each rerun once more, with no cap on reruns (each cell's `reruns` counts them); the launch loop's own bounds hold inside each.

## validation.yaml

In the device folder, part of the unit (a publish moves it aside with `manifest.yaml`): `schemaVersion: 1`, `runs: {<run>: {checkedBy, fails, findings}}`, `<run>` the process folder under `benchmark/` (`process-<n>`, `<pass>/process-<n>`); each check replaces its runs' entries. `checkedBy`: `block_end` or `restart`. A finding: `code`, `scope` (`case`, `run`), `run`, `case`, `detail`, `severity` (`fail`, `note`).

## Audit

`pipeline.py --audit RESULTS` (`lib/cryptobench/cryptobench/stages/measurement/validation/audit.py`) reads, never changes: every unit under `RESULTS` holding `manifest.yaml` and `benchmark/`, outside `superseded/` and `rejected/`, through its block records and `check_run`; a unit holding a record of another `schemaVersion` is refused by its line (`refused:` in its entry), the other units are audited, and the audit ends `unsupported_schema_version: <n> of <m> units refused, ...`, exit 65.

`RESULTS/audit.yaml`: `schemaVersion: 1`, `units: {<unit>: {<pass or single>: {runs, cases: {<id>: {runsPresent, relaunched, rejected, findings {code: runs}, outliers}}, absent, needed}}}`; `outliers`: the runs whose median of `timeNs.runs` is outside Tukey's fences (1.5 × IQR) over the case's runs, from 4 runs on; flagged only.

- `absent`: `[{run, case, code, reruns}]`, every cell a rerun measures again, by the rerun's own walk of the blocks it keeps (`resume.absent_cells` over `resume.kept_records`), in the order it fills them ([Absent cells](#absent-cells)); `code` the first fail's, `never_measured` for a block never recorded, `block_unverified` for a block a rerun cannot keep and every block after it. `reruns` the unit manifest's `absent:` entry's for the cell, 0 without one. `needed`: `{<id>: runs}` the valid runs each case still lacks against the pass's `repetitions`.
- Printed per cell `absent:    <unit> <pass>: run <n>: <id> (<code>)`, `(<code>, still absent after <r> reruns)` when `reruns` is above 0, then per pass `needed:    <unit> <pass>: <total> runs: <id> <k>, ...`; nothing is measured and the device is not touched.
