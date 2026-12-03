# Stops

## Terminate

- `../../lib/cryptobench/cryptobench/shared/stop/codes.py` holds every stop, warn and skip code once; `../../lib/cryptobench/cryptobench/shared/stop/terminate.py` `terminate(code, detail, ...)` is where an overridable code's action is decided. `terminate` resolves the action, emits one `finding` event with `data.code`, `data.action` and `data.next` (its `status.log` line), then raises `Halt(code, detail, next_step)` on `stop`, or returns `warn` (the item kept) or `skip` (left out and counted) to its caller.
- `failure.py` maps a `Halt` to its code's exit; any other coded failure is one `error` event with `data.code`; a step that ends in a `Halt` records `data.reported` on its end, and `status.log` shows the `terminate` line only. A guide step's other coded failure is `<step>_failed`, the inner code in `data.inner` and first in the detail; an uncoded one is a `bug`, the step's end its `stop`, also when a command the step runs in-process raised it; a command another one runs in-process writes no `error` event of its own, and its caller's `<step>_failed` line carries its code. When that inner code is `primitive_not_screened`, `data.next` is `read <device>/log/details/primitives_missing.yaml; ` and that code's own next, in place of the generic one below ([run-log.md](run-log.md)). A code with no `Halt` is a coded exception whose `.code` `failure.py` records; a failure with no `.code` has no code.

## Settings

| key | values | on a bad value |
|---|---|---|
| `stops.<code>` of an overridable code | the code's allowed actions below | one warning `invalid: stops.<code> <value>, one of [...]; using the default <default>`, then the default |
| `stops.<code>` of a fixed code | none | one warning `stop_fixed: stops.<code> <value>, <code> is fixed (<why>); ignored` when the code fires |

- Each key is read when its code fires, through its `inputs/table.py` row (`STOP_ROWS`), by `config/stops.py`; the first command of a run that loads settings installs the reader; a command it runs in-process keeps it; without one each code takes its default.

## Codes
Exit: the code's class in `codes.yaml` (`class:`) and its number, which `failure.py` returns; argparse refusals exit 2 before any code is reached.

| code | default | `stops.<code>` | exit (class) | next |
|---|---|---|---|---|
| `bundled_missing` | `warn` | `warn`, `stop` | 1 (failed) | add the providers to providers.bundled in global.yaml, or set device.bundled.fromApps |
| `not_on_device` | `warn` | `warn`, `stop` | 1 (failed) | add it to providers.bundled in global.yaml and rerun the device stage |
| `perf_mode_unmeasured` | `stop` | `stop`, `warn` | 1 (failed) | measure on a device (guide --device), or drop the metric from apps.perfMode |
| `perf_mode_maybe_unmeasured` | `warn` | `warn`, `stop` | 1 (failed) | set run.harness.energy.capture: measured, or rely on the test set |
| `energy_invalid` | `warn` | `warn`, `stop` | 1 (failed) | the case has no energy number; rerun it with a longer window or more operations |
| `energy_unreadable` | `warn` | `warn`, `stop` | 1 (failed) | check the energy.json files the manifest lists |
| `thermal_throttled_at_end` | `warn` | `warn`, `stop` | 1 (failed) | the case ended throttled; let the phone cool, or read its numbers with care |
| `no_required_metric` | `skip` | `skip`, `stop` | 1 (failed) | the case has no required metric runs; check the benchmark transcript |
| `variant_unrepaired` | `skip` | `skip`, `stop` | 1 (failed) | the case measures a path no call site pattern maps to; its numbers stay in benchmark.json, perf-repair leaves it out |
| `invariant_undecided` | `warn` | `warn`, `stop` | 1 (failed) | the source does not decide a rule; run python3 -m perfrepair.validation.invariants on the device folder and check each undecided finding by hand |
| `run_metrics_overridden` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | remove run.metrics from the run config; apps.perfMode decides what is measured |
| `missing_dependency` | `stop` | fixed: the input is unusable | 69 (device) | pip install -r requirements.txt |
| `screening_catalog_mismatch` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | rerun grouping build, or set device.screening.catalog to the catalog screen.json names |
| `charter_mismatch` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | move the outbox aside or restore the prompts it was made with |
| `missing_device_stage` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | run the device stage once for this device, or leave --device-results unset |
| `outbox_unversioned` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | move the records into a fingerprint folder or remove them |
| `outbox_active_invalid` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | rewrite the active pointer to an existing fingerprint folder |
| `outbox_missing` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | restore the outbox folder the active pointer names, or remove the pointer |
| `outbox_fingerprint_invalid` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | the fingerprint is not a charter hash; remove the folder |
| `outbox_unkeyed` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | remove the records the current items do not key |
| `device_id_changed` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | the device changed between identify and probe; rerun on one device |
| `setup_mismatch` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | restore the setup the line names, or set device.benchmark.onSetupMismatch: rerun to measure the whole benchmark again |
| `not_benchmarked` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | measure the gaps the line lists: rerun the guide with its device stage, or read log/details/benchmark_coverage.yaml |
| `merge_refused` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | the stored benchmark is kept whole; rerun the guide |
| `device_not_in_results` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | pass --device-results or set device.id |
| `several_device_results` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | pass --device-results or set device.id |
| `no_device_results` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | run the device stage, or point --results-root at a results root |
| `not_device_results` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | pass a device folder cryptobenchmark wrote |
| `scoped_plan_mismatch` | `stop` | fixed: continuing would mix runs or devices | 1 (failed) | rerun the app's device step |
| `device_busy` | `stop` | fixed: continuing would mix runs or devices | 75 (busy) | wait for the other run on the device folder or phone to end |
| `missing_results` | `stop` | fixed: nothing is left to run | 1 (failed) | pass a device folder cryptobenchmark wrote |
| `several_project_roots` | `stop` | fixed: nothing is left to run | 1 (failed) | pass one of the project roots as --app |
| `no_options` | `stop` | fixed: nothing is left to run | 1 (failed) | see each scope's reason in dossiers.json noOptions |
| `no_replacement` | `stop` | fixed: nothing is left to run | 1 (failed) | every scope is kept; nothing to edit |
| `no_edit_applied` | `stop` | fixed: nothing is left to run | 1 (failed) | see each edit's reason in edits.json |
| `edit_invalid` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `harness_invalid` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `target_missing` | `stop` | fixed: nothing is left to run | 1 (failed) | fix the apps.targets entry; its earlier results stay |
| `run_exists` | `stop` | fixed: nothing is left to run | 1 (failed) | set onExisting to resume or overwrite, or name another run id |
| `no_targets` | `stop` | fixed: nothing is left to run | 1 (failed) | fix apps.targets: no entry is an app; the skip lines above say why |
| `prerequisites_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `targets_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `grouping_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `interop_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `app_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `dossier_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `upgrade_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `replace_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `edit_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `harness_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `device_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `report_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `summary_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the lines the step printed above; fix and rerun the guide |
| `pipeline_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | read the transcript line the status names |
| `pipeline_timeout` | `stop` | fixed: nothing is left to run | 1 (failed) | raise timeouts.pipeline, or check the device |
| `identify_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | run apps/benchmark-runner/pipeline.py --identify by hand to see why |
| `claude_cli_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | log in to the claude CLI, or check its binary and budget |
| `claude_cli_timeout` | `stop` | fixed: nothing is left to run | 1 (failed) | raise timeouts.claude, or check the claude CLI |
| `claude_api_failed` | `stop` | fixed: nothing is left to run | 1 (failed) | check ANTHROPIC_API_KEY and the API status |
| `claude_api_missing` | `stop` | fixed: nothing is left to run | 1 (failed) | pip install -e '.[api]' |
| `bug` | `stop` | fixed: nothing is left to run | 70 (bug) | the traceback is in log/bug.log; report it |
| `missing_file` | `stop` | fixed: the input is unusable | 66 (no_input) | pass a file that exists |
| `invalid` | `stop` | fixed: the input is unusable | 78 (config) | fix the value in perfrepair.yaml, the environment or the flag the message names |
| `unreadable_yaml` | `stop` | fixed: the input is unusable | 65 (data) | fix the YAML of the file the message names |
| `secret_key` | `stop` | fixed: the input is unusable | 2 (usage) | move the secret to the environment or .env |
| `missing_input` | `stop` | fixed: the input is unusable | 1 (failed) | set the input, or restore its packaged default |
| `unknown_gateway` | `stop` | fixed: the input is unusable | 1 (failed) | name a registered gateway: claude or dry-run |
| `missing_secret` | `stop` | fixed: the input is unusable | 1 (failed) | set the secret in the environment or .env |
| `missing_field` | `stop` | fixed: the input is unusable | 65 (data) | rerun the step that writes the file the message names, or fix it |
| `unsupported_schema_version` | `stop` | fixed: the input is unusable | 65 (data) | rerun the step that writes the file the message names, or fix it |
| `placeholder_missing` | `stop` | fixed: the input is unusable | 1 (failed) | fix the prompts folder or prompts.yaml the message names |
| `missing_directory` | `stop` | fixed: the input is unusable | 1 (failed) | fix the prompts folder or prompts.yaml the message names |
| `prompt_missing` | `stop` | fixed: the input is unusable | 1 (failed) | fix the prompts folder or prompts.yaml the message names |
| `prompt_unknown` | `stop` | fixed: the input is unusable | 1 (failed) | fix the prompts folder or prompts.yaml the message names |
| `value_mismatch` | `stop` | fixed: the input is unusable | 1 (failed) | fix the prompts folder or prompts.yaml the message names |
| `lifetime_mismatch` | `stop` | fixed: the input is unusable | 1 (failed) | a conversation was started out of order; report it |
| `not_a_directory` | `stop` | fixed: the input is unusable | 2 (usage) | pass the app's source folder as --app |
| `not_readable` | `stop` | fixed: the input is unusable | 66 (no_input) | make the app folder readable |
| `not_android_project` | `stop` | fixed: the input is unusable | 2 (usage) | pass a folder holding an Android project root |
| `escapes_root` | `stop` | fixed: the input is unusable | 2 (usage) | remove the link that leaves the app folder |
| `too_large` | `stop` | fixed: the input is unusable | 2 (usage) | pass a smaller project root |
| `over_budget` | `stop` | fixed: the input is unusable | 78 (config) | raise the budget the message names in perfrepair.yaml, or find why the item's message grew |
| `spend_cap_reached` | `stop` | fixed: every later model call would pass the cap too | 78 (config) | raise <role>.spendCap in perfrepair.yaml, or rerun the guide, which resumes where the cap stopped it |
| `bundled_catalog_yaml` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `interchange_component` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `interchange_key` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `names_catalog_duplicate` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `names_oid_split` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `names_schema` | `stop` | fixed: the input is unusable | 65 (data) | fix the catalog file the message names |
| `groups_invalid` | `stop` | fixed: the input is unusable | 65 (data) | fix the catalog file the message names |
| `screening_shape` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `screening_yaml` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `algorithms_invalid` | `stop` | fixed: the input is unusable | 65 (data) | fix the catalog file the message names |
| `recipes_invalid` | `stop` | fixed: the input is unusable | 65 (data) | fix the catalog file the message names |
| `deviations_invalid` | `stop` | fixed: the input is unusable | 65 (data) | fix the catalog file the message names |
| `glossary_unknown` | `stop` | fixed: the input is unusable | 1 (failed) | fix the catalog file the message names |
| `algorithm_unknown` | `stop` | fixed: the input is unusable | 1 (failed) | name an algorithm or group id the catalogues hold |
| `provider_build_unknown` | `stop` | fixed: the input is unusable | 1 (failed) | name a build key of `../../algorithms/provider-builds.yaml`, or a name only one build carries |
| `events_unreadable` | `stop` | fixed: the input is unusable | 1 (failed) | move the unreadable events.jsonl aside |
| `item_not_configured` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the device stage with the item in the run config |
| `manifest_without_device_id` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the benchmark |
| `missing_effective` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the device stage |
| `missing_parameters` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the inbound stage (or the guide's device stage) |
| `missing_probe` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the device stage |
| `missing_step` | `stop` | fixed: the input is unusable | 1 (failed) | run the app's earlier steps first |
| `no_dossier` | `stop` | fixed: the input is unusable | 1 (failed) | rerun repair dossier, then repair edit, for the app |
| `artifact_invalid` | `stop` | fixed: the input is unusable | 1 (failed) | read the problems the line lists; rerun the step that wrote the artifact |
| `invariant_failed` | `stop` | fixed: the input is unusable | 1 (failed) | run python3 -m perfrepair.validation.invariants on the device folder; fix each blocking finding it prints |
| `no_benchmark` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the benchmark |
| `delta_unconfigured` | `stop` | fixed: the input is unusable | 1 (failed) | restore the stored benchmark's config the line names, or rerun the device stage |
| `no_events` | `stop` | fixed: the input is unusable | 1 (failed) | run a command against the device folder first |
| `no_reports` | `stop` | fixed: the input is unusable | 1 (failed) | run the guide with --device first |
| `no_screen` | `stop` | fixed: the input is unusable | 1 (failed) | rerun grouping build, assign and report |
| `primitive_line_collision` | `stop` | fixed: the input is unusable | 1 (failed) | rerun the inbound stage (or the guide's device stage) |
| `primitive_not_screened` | `stop` | fixed: the input is unusable | 1 (failed) | grouping/items.json and the benchmark are from different runs; rerun the device stage |
| `review_verdict` | `stop` | fixed: the input is unusable | 1 (failed) | fill the verdict column with one of the listed values |
| `run_context` | `stop` | fixed: the input is unusable | 1 (failed) | report it |
| `run_unknown` | `stop` | fixed: the input is unusable | 1 (failed) | name a run log summary lists |
| `unknown_key_ignored` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | remove the key, or fix its spelling |
| `alias_conflict` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | nothing; a catalogued name keeps the catalog's function, any other is asked; settle the alias in name-index.yaml |
| `perf_mode_extra` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | drop the measurement from the run config to save device time |
| `append_repaired` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | nothing; the partial line stays and readers skip it |
| `log_dropped` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | name the device folder earlier in the command |
| `stop_fixed` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | remove the stops.<code> entry |
| `interop_unverified` | `warn` | fixed: a notice; nothing to choose | 1 (failed) | the option stays and a replace to it declares unverified_interop; only a line naming a missing device or config has a fix: make it and rerun the guide |

- `artifact_invalid` naming `record <n>` after a run that ended in a `bug`: the record was committed before it was applied, so every later run refuses that outbox; delete that last record, `<outbox>/<fingerprint>/<n>.json` (zero-padded), and rerun, which asks that item again.
