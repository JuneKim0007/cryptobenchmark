# Log

## Diagram

```mermaid
flowchart LR
    C[crypto_log level code detail] -- level test --> R[one record: level and tier]
    P[a plain logging record] --> R
    R --> T[tty: level against -q, --log-level or -v]
    R --> F[crypto.log: stored tiers, a line per record]
    R --> E[log/events.jsonl: stored tiers, the structured record]
    R --> M[problems: very_important, while the measured route runs]
```

## Levels
| level | name | tty label | a code's kind in `codes.yaml` that takes it |
|---|---|---|---|
| `CRYPTO_DEBUG` | `debug` | `debug: ` | `debug` |
| `CRYPTO_INFO` | `info` | none | `outcome` |
| `CRYPTO_NOTICE` | `notice` | `notice: ` | `notice` |
| `CRYPTO_WARN` | `warn` | `warning: ` | `warning` |
| `CRYPTO_ERROR` | `error` | `error: ` | `error` |

- `crypto_log(level, code, detail)` (`lib/cryptobench/cryptobench/shared/log/crypto_log.py`) tests the level before it builds the record; `level` None takes the code's kind; a code `codes.yaml` lacks has no level.
- A log object carries context (`target`, `suite`, `pass`, `process`); `derive()` adds to it; the context is the record's subject.
- The forms on a log object:

| call | for | level | tier |
|---|---|---|---|
| `crypto_log(level, code, detail)` | a line whose code is its own argument; a failure line names `CRYPTO_ERROR` | `level`, else the code's kind | the code's, else important |
| `coded("code: detail")` | a line the run goes on after | the code's kind capped at warn; text without a known code warn | the code's |
| `adopt(output)` | each line a child printed | the code's kind, else the line's level label, else info, capped at warn | the code's, else important |
| `data(label, value)` | `results:`, `wrote:`, `identity:`, `took:`, `summary:`, `index:` | info, printed whatever the threshold | core |
| `progress(name, text, level)` | a progress line a data file already holds | `level` (info) | slightly_decorative (info), decorative (debug) |
| `echo(level)`, `INFO_LINE`, `DEBUG_LINE` | a step's line printer | `level` | important |

- Error is the failure line alone: `exit_line()` (`lib/cryptobench/cryptobench/shared/stop/exit_line.py`) for `pipeline.py`, perf-repair and the facade, the bootstrap `failure.fail`, a failed check, a Kotlin `error:` line, a `terminate()` stop's Halt.
- `answer(text)` and `dump(text)` (`lib/cryptobench/cryptobench/shared/log/tty.py`) are not records: a command's output on stdout whatever the threshold (a listing, the explain table, the facade tree, the analysis summary when analyze.py runs alone (under pipeline.py it follows the threshold), a perf-repair command's result), and on stderr a tool's `--stacktrace` dump or a bug's traceback.
- A plain `logging` record under a command's root reaches the same targets, the tty once; no module logs that way.
- `--log-level` takes the names above; `warning` is refused with the list.

## Stops
| class | exit | codes |
|---|---|---|
| ok | 0 | `all_cases_skipped` |
| failed | 1 | every code without a `class:` in `codes.yaml` |
| usage | 2 | an argument parser's refusal, a refused flag combination (`usage: <why>`), `log_level_invalid`, the app gate's refusals |
| data | 65 | `unreadable_yaml`, `invalid_json`, `unsupported_schema_version`, `missing_field` |
| no_input | 66 | `missing_file`, `not_readable` |
| device | 69 | `no_device` and the other device codes, `missing_dependency` |
| bug | 70 | `bug`: an uncoded exception |
| cannot_create | 73 | `results_unwritable`: a results root, its lock or a phone lock that cannot be written |
| busy | 75 | `device_busy`, `timeout` |
| config | 78 | `unknown_keys`, `wrong_type`, `invalid`, `no_global_config` and the other config refusals |
| interrupted | 128 + signal | `interrupted`: SIGINT 130, SIGTERM 143, SIGHUP 129 |

- A code's class is its `class:` beside `kind:` in `codes.yaml`; `glossary.exit_of` gives the number.
- The failure line is `exit_line(error)`: a coded error its own text, a failed child `subprocess_failed: <command> exited <n>`, an interrupt `interrupted: stopped by <signal>; next: <step>`, anything else `bug: <type>: <message>` with the traceback in the record's `data.traceback` (and in `log/bug.log` where perf-repair keeps one; a command without one prints it on stderr, before its `error:` line).
- A `SystemExit` (an argument parser's, `failure.fail`'s) passes through untouched.

## Tiers
| tier | a record of it | terminal | `crypto.log`, `log/events.jsonl`, perf-repair views | problems |
|---|---|---|---|---|
| `core` | a data line; a structured event (`emit()`, run start and end) | level against the threshold; a data line always | yes | no |
| `very_important` | a code of kind `error` or `warning`; a notice or outcome with `tier: very_important` in `codes.yaml`; a failure line | level against the threshold; on stderr whatever the threshold once the log files failed | yes | yes |
| `important` | any other code; an uncoded line | level against the threshold | yes | no |
| `slightly_decorative` | `progress()` at info | level against the threshold | no | no |
| `decorative` | `progress()` at debug | level against the threshold | no | no |

- A code's tier is its `tier:` in `codes.yaml` when it has one, else its kind's (`KINDS`, `lib/cryptobench/cryptobench/shared/log/levels.py`, each kind's level and tier).
- No flag removes a stored record from a file or from problems; the terminal follows the level alone, except a data line (always shown) and, once the log files failed, a core or very_important line (`LAST_COPY`).
- A finding without an action (a rejected edit's) prints on the terminal and goes to events.jsonl, not to crypto.log.
- A structured event without a line stays off the terminal; a `terminate()` warning or skip is its line at warn (`warning: <subject>: <code>: <detail>; next: <next step>`) and its `[warn]` line in crypto.log, a stop the Halt's error line alone.

## Targets
| target | threshold | line |
|---|---|---|
| tty | `--log-level debug\|info\|notice\|warn\|error`, `-q` (error), `-v` (debug); else `CRYPTOBENCH_LOG_LEVEL`; else `info` | `<label><subject>: <code>: <detail>`; errors on stderr, the rest on stdout (perf-repair commands: stderr) |
| `crypto.log` beside the `manifest.yaml` a standalone `pipeline.py` run binds (a unit, a harness `checked/`, a session folder); `log/crypto.log` in a perf-repair command's device folder, which every `pipeline.py` joined to its run appends to | the stored tiers, every level | `<UTC time> [<level>] <code>: <subject>: <detail>`, appended and flushed per line |
| `log/events.jsonl` | the stored tiers, every level | one Event, schema 1 ([run-log.md](../apps/perf-repair/docs/run-log.md)) |
| problems: the run's manifest `problems` and each block record's run `problems` | `very_important`, every level, from the start of `pipeline.py`'s measured route (discovery and configure included; `problems.kept_in`) | `<code>: <subject>: <detail>` |

- The flags go before or after a subcommand; across a parser and its subcommand the last one given wins; two on one parser are the parser's refusal, exit 2.
- Every entry point's parser is `LogParser` (`lib/cryptobench/cryptobench/shared/log/flags.py`): `pipeline.py`, `apps/cli/facade.py` and every `perfrepair` command; each sets `CRYPTOBENCH_LOG_LEVEL`, which a child sharing the terminal inherits.
- A child whose output its parent captures logs every level: a session worker writes them to its target log, which the session reads (`last(ERROR)`, `last(RESULTS)`) and relays nothing of; perf-repair relays a `pipeline.py` child's lines at its own threshold, on its own tty streams, flushed per line.
- An invalid `CRYPTOBENCH_LOG_LEVEL` is `log_level_invalid: CRYPTOBENCH_LOG_LEVEL: <value> is not one of debug, info, notice, warn, error`, the parser's refusal, exit 2.
- A file the log cannot write is one `warning: log_unwritable: <file>: <reason>; the run goes on without its log files` line on stderr; the run goes on, its files take no more records, and each later core or very_important line the threshold hides goes to stderr.
- Records before the folder is known are kept in order, a progress line never among them; a run that never names a folder and fails writes them to `~/Library/Logs/cryptobench/<run id>/` (elsewhere `${XDG_STATE_HOME:-~/.local/state}/cryptobench/log/<run id>/`; a joined child `<run id>-<pid>/`), with `early_log: ...` in the file only; a usage refusal and a finished run write none; never pruned.
- A closed stdout ends no run: the line is lost, the records are written.
- Each run in a text log sits between its `run <id> started: <command>` and `run <id> ended: <outcome> in <s>s` lines, every command's `<outcome>` `ok`, `failed` (its failure line has a code), `bug`, `interrupted` or `exit <n>` (the step's own exit); one process writes a file at a time. Exit 70 has two words: `bug` when the bug was raised to the command's end, `exit 70` when the step caught it, went on and returned 70 (a guide whose app or a target's detect ended in a bug).
- A unit's `crypto.log` holds that unit's runs: its measuring run and any `--check` or `--interop` run published beside it; it moves aside with the unit's manifest when the next run replaces the unit ([results.md](results.md#device-folder)). A session folder's and a harness `checked/` crypto.log gain each rerun the same way.
- `log/crypto.log` holds perf-repair's runs and the records of every `pipeline.py` joined to them, whatever folder the child binds (the device folder, `delta/results/<id>/`, `<app>/checked/`); it and `log/events.jsonl` never move.
- No log file is pruned or rotated by the code; trimming them is left outside, as nginx leaves rotation to logrotate.
- `pipeline.py` binds the folder a unit is published to (`results:`), a harness run's `checked/` and a session's folder.
- `CRYPTOBENCH_LOG_RUN` is `<run id> <parent pid> <parent's text log>`; perf-repair sets it for each `pipeline.py` it starts. A child whose parent pid is its live parent joins that run: no `run_start` or `run_end` of its own, its text lines appended to the parent's file. Any other value is ignored with one debug line, and the child is a run of its own.
- A process's own data lines are on stdout and in its log files; no threshold hides them. Relayed by perf-repair they are INFO lines, hidden at `-q`; perf-repair reads them from the pipe and the transcript, not the terminal.
- A child that logs on its own (a joined `pipeline.py`) is relayed: printed as it wrote it at this process's threshold, never stored here. A child that cannot log (the gradle tool, the energy scripts, the analysis scripts) is adopted: its lines join this process's log once it has exited; the gradle tool's error lines are the failure, worded by the caller.
- `--stream` changes only the terminal: the tool's stderr and the instrumentation status lines are relayed while it runs, both pipes drained at once, and the records are the ones a run without it logs, written after the tool exits.
