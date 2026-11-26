# Log

## Diagram

```mermaid
flowchart LR
    C[crypto_log level code detail] -- level test --> R[one record]
    P[a plain logging record] --> R
    R --> T[tty: threshold from --log-level or -q]
    R --> F[crypto.log: every level, a line per record]
    R --> E[log/events.jsonl: the structured record]
```

## Levels
| level | name | tty label | a code's kind in `codes.yaml` that takes it |
|---|---|---|---|
| `CRYPTO_DEBUG` | `debug` | `debug: ` | none |
| `CRYPTO_INFO` | `info` | none | `outcome` |
| `CRYPTO_NOTICE` | `notice` | `notice: ` | `notice` |
| `CRYPTO_WARN` | `warn` | `warning: ` | `warning` |
| `CRYPTO_ERROR` | `error` | `error: ` | `error` |

- `crypto_log(level, code, detail, *, problems=None)` (`lib/cryptobench/cryptobench/shared/log/crypto_log.py`) tests the level before it builds the record; `level` None takes the code's kind; a code `codes.yaml` lacks has no level.
- `problems` gets the line whatever the thresholds.
- A log object carries context (`target`, `suite`, `pass`, `process`); `derive()` adds to it; the context is the record's subject.
- A coded line's level is its code's kind; a code used both to stop and to go on is two codes (`invalid` and `invalid_ignored`, `setup_mismatch` and `setup_rerun`, `bundled_missing` and `bundled_still_missing`).
- A failure line (`failure.fail`, perf-repair's `error_line` and bug line) is `CRYPTO_ERROR` whatever its code; `warn(line, problems)` is `crypto_log` at `CRYPTO_WARN` of a `code: detail` line, the runner code's warning call.
- A plain `logging` record under a command's root reaches the same targets, the tty once; no module logs that way.
- `--log-level` takes the names above; `warning` is refused with the list.

## Targets
| target | threshold | line |
|---|---|---|
| tty | `--log-level debug\|info\|notice\|warn\|error`, `-q` (error); else `CRYPTOBENCH_LOG_LEVEL`; else `info` | `<label><subject>: <code>: <detail>`; errors on stderr, the rest on stdout (perf-repair commands: stderr) |
| `crypto.log` beside a standalone `pipeline.py` run's `manifest.yaml`; `log/crypto.log` in the device folder for a perf-repair command and a `pipeline.py` joined to its run | every level | `<UTC time> [<level>] <code>: <subject>: <detail>`, appended and flushed per line |
| `log/events.jsonl` | every level | one Event, schema 1 ([run-log.md](../apps/perf-repair/docs/run-log.md)) |

- The flags go before or after a subcommand; one given after it wins.
- Every entry point's parser is `LogParser` (`lib/cryptobench/cryptobench/shared/log/flags.py`): `pipeline.py`, `apps/cli/facade.py` and every `perfrepair` command; each sets `CRYPTOBENCH_LOG_LEVEL`, which a child sharing the terminal inherits.
- A child whose output its parent captures logs every level: a session worker writes them to its target log, which the session reads (`last(ERROR)`, `last(RESULTS)`) and relays nothing of; perf-repair relays a `pipeline.py` child's lines at its own threshold, on its own tty streams, flushed per line.
- An invalid `CRYPTOBENCH_LOG_LEVEL` is `log_level_invalid: CRYPTOBENCH_LOG_LEVEL: <value> is not one of debug, info, notice, warn, error`, the parser's refusal, exit 2.
- A file the log cannot write is one `error: log_unwritable: <file>: <reason>; the run goes on without its log files` line on stderr; the run goes on and its files take no more records.
- Records before the folder is known are kept in order; a run that never names a folder writes neither file.
- One writer per file: the unit's `crypto.log` holds one standalone `pipeline.py` run, from its `run <id> started: <command>` line to its `run <id> ended: <outcome> in <s>s` line, and moves aside with the unit's manifest at the next run ([results.md](results.md#device-folder)); `log/crypto.log` (perf-repair's runs, each bracketed by its own lines, and the records of the `pipeline.py` runs joined to them) and `log/events.jsonl` never move.
- `pipeline.py` binds the folder a unit is published to (`results:`), a harness run's `checked/` and a session's folder.
- A child whose `CRYPTOBENCH_LOG_RUN` names a run joins it: no `run_start` or `run_end` of its own; perf-repair sets it for each `pipeline.py` it starts.
- A process's own `results:`, `wrote:`, `identity:` and `took:` lines are data lines on stdout; no threshold hides them. Relayed by perf-repair they are INFO lines, hidden at `-q`; perf-repair reads them from the pipe and the transcript, not the terminal.
- A relayed line is printed as the child wrote it; the gradle tool's passed-on lines are logged at their own level instead.
