# Docs

```
docs/architecture.md : Gradle projects, project dependencies, languages and the Python layout, stage YAML contract, isolation build
docs/device-session.md : the device session: passes, a process per case, order, temperature, thermal gate, warm-up, device time
docs/devices.md : pipeline.py --devices: the listing, its states and codes, the alias file
docs/energy-manafa.md : the manafa energy source: dependency, session, pre-flight, not_measured reasons
docs/energy.md : energy capture modes, config keys, sources, rail pre-flight, apps/benchmark-runner/energy, joules output
docs/facade.md : apps/cli/facade.py: the settings index, the direction rule, the check, the phases
docs/index.md : this map
docs/log.md : log levels, crypto_log, the tty, crypto.log and events.jsonl targets, --log-level, -q and -v, the inherited level, tiers, the problems target
docs/results.md : results/<device_id>/ layout, manifest.yaml, clocks.yaml and facts.yaml fields
docs/run.md : prerequisites, apps/benchmark-runner/pipeline.py flags, probe store, device run
docs/sessions.md : session.yaml, target resolution and its codes, --check-session, --session: workers, status lines, the session folder, summary and index.yaml
docs/shared-functions.md : generated: benchmark runner, cli, tools and lib functions other modules import: module, signature, rule, callers
docs/timeouts.md : the ceiling of each host subprocess step and why its value
docs/tools.md : tools/ builds: commands, arguments, outputs
docs/validation.md : the result rules table, rejected/ attempts, relaunched entries, check_run at a process's and a block's end, validation.yaml, the --audit
```
