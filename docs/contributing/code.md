# Code

## Calls
- `docs/architecture.md` : Gradle projects, project dependencies, languages, stage YAML contract, isolation build
- `docs/tools.md` : tools/ builds, commands and outputs

## Rules
- generality: module main code names no device, provider or algorithm; selection comes from `config/` and the recorded capture and trial; tests, fixtures and `config/` may name them.
- capability: probe a per-device difference, record it in the trial or facts, and select behaviour from the recorded value; never branch on a provider name.
- dependency: add no project dependency beyond the table in `docs/architecture.md`.
- dependency: `:jca`, `:files`, `:document` and `:settings` depend on no project, `:records` only on `:document`, `:catalogue` only on `:files`; `:environment:contract` only on `:document`; `:environment:discovery` depends only on `:jca`, `:environment:contract`, `:files` and `:document`.
- files: every file and folder name a Kotlin stage names is a constant of `:files`; `tools/module-isolation/names_check.py` checks them against Python's `CONTRACT` and `CONTRACT_PARTS` and bans hand-written names outside the module.
- contract: a stage reads another stage's output from its file (capture, trial, inventory, effective, prepared, benchmark.json), never through that stage's classes.
- shared code: a module compiles against another module's classes only through the handoff types below; widening a list is a reviewed change to this guide.
- shared code: `:environment:discovery` and `:preparation` use jca's `Attempt`, `ErrorText`, `PeerPair`; `:benchmark` and `:android` androidTest use jca's `Attempt`; it is the one catch rule (an Exception or LinkageError is a result, any other Error escapes), never copied.
- shared code: `:environment:discovery`, `:preparation` and `:benchmark` use jca's `ParameterBinder`, `BoundParameters`, `BindPolicy`, `BindException`: the one parameter-tree binder, never copied.
- shared code: `:environment:discovery`, `:config`, `:preparation`, `:benchmark` and `:android` androidTest use `:files` without a list; it holds names and pure rules only.
- shared code: `:environment:discovery`, `:config` and `:preparation` use `:document` without a list; `:benchmark` uses its `AtomicFile`, `DocumentFields`, `YamlCodec`, `DocumentReader`, `MapDocument`, `VersionedFile`, `YamlFile`, `YamlFiles`, `:android` androidTest its `YamlCodec`, `YamlLine`.
- shared code: `:records` uses document's `ErrorCode`, the one code pattern.
- shared code: `:environment:contract` uses document's `SchemaVersion`, `DocumentFields`, `DocumentReader`, `VersionedFile`, `YamlFiles` (each handoff document is its own reader); `:environment:discovery` uses `:environment:contract` without a list.
- shared code: `:config` uses contract's `Handoff`, `bundled.BundledProvider` and, to project the read capture and trial into its views, `RuntimeDocument`, `CapturedEnvironment`, `ProviderEntry`, `RuntimeInfo`, `ServiceEntry`, `TrialReport`, `ServiceTrialEntry`, `TransformationTrialEntry`, `DefaultRunOutcome`, `KeystoreSection`, `KeystoreRow`; settings' `EnergySettings`, `Facts`, `HarnessSettings`, `Metric`, `OnFailure`, `PassSettings`, `Phase`, `RunKeys`, `Unsupported`, and the key table `Section`, `Leaf`, `Nested`, `Values` for its own setting blocks; records' `Skip`, `StoppedOnFailureException`; catalogue's `EngineRows`.
- shared code: `:preparation` uses contract's `Handoff` and, to project the read capture and trial into its views, `CapturedEnvironment`, `ProviderEntry`, `RuntimeInfo`, `ServiceEntry`, `TrialReport`, `ServiceTrialEntry`, `TransformationTrialEntry`, `TrialOutcome`, `DefaultRunOutcome`; settings' `HarnessSettings`, `Metric`, `OnFailure`, `Phase`, `RunKeys`; records' `Skip`, `StoppedOnFailureException`; catalogue's `EngineRows`.
- shared code: `:benchmark` uses preparation's `BenchmarkCase`, `Operation`, `PreparedCase`, `Invocations`, `Invocation`, the peer check's `PeerEngine`, `ProducedCall`, `Consumer`, `Travel`, `Outcome` and `OutputBytes`, and for `RunnablePlan` `Preparation`, `Listing`, `PreparationException`, `PreparedFile`, `SkipFile`, `GlobalSettings`, `FailureText`, settings' `HarnessSettings`, `EnergySettings`, `CpuSettings`, `Metric`, `OnFailure`, `PassSettings`, and records' `Skip`, `StoppedOnFailureException`.
- shared code: `:android` androidTest uses preparation's `Preparation`, `DiscoveryCapability`, `InteropRun`, `InteropPlanFile`, `InteropFile`, `Invocations`, `PreparedCase`, `BenchmarkCase`, `Operation`, `KeyPlanner`, `KeyRecipe`, `KeyMaterial`, `KeyMaterialGenerator`; benchmark's `MetricSamples`, `PlanCheck`, `RunnablePlan`, `Refusal`, `EnergyCapability`, `CaseSettings`, `CaseRuns`, `Energy`, `WindowMarker`; settings' `CpuSettings`, `Metric`; records' `Skip`; discovery's `Discovery`, `BundledInstaller`, `BundledProviders`, `ProviderFactory`, `ProbeDirectory`.
- shared code: `tools/` drivers call module entry points and writers; they are not modules and carry no handoff list.
- timing: build keys, inputs and parameters in `:preparation`; the timed block calls only the prepared `Invocation`.
- android: code in contract, discovery, settings, records, catalogue, document, preparation and benchmark uses only APIs in `android.jar`; `tools/android-api-check` compiles it without the JDK.
- jvm: modules and tools target Java 17.
- package: package root is `io.github.junekim0007.cryptobench`.
- package: Kotlin sources under `apps/benchmark/modules/<m>/src/main/kotlin/` omit the package-root folders; `:android` keeps full package folders.
- java: Java sources mirror the full package as folders under `src/main/java/`.
- errors: messages start with a snake_case code: `<code>: <detail>`; a refusal naming a file: `<code>: <file>: <detail>`.
- examples: config, preparation and benchmark keep `example/<module>_<responsibility>_example.(yaml|json)` and a test that compares them with what the code writes.
- gradle: every Gradle build uses the one wrapper `apps/benchmark/gradlew`; run `apps/benchmark/cli` or a `tools/` build through `apps/benchmark/gradlew -p <dir>`.
- python: a new host dependency goes in the root `requirements.txt`, and in `apps/benchmark-runner/dependencies.py` when only some runs need it; `apps/benchmark-runner/energy/requirements.txt` and `requirements-manafa.txt` stay for a separate `--energy-python`.
- output: a progress, notice, warning or error line goes through `crypto_log` (`lib/cryptobench/cryptobench/shared/log/crypto_log.py`), a coded one with its code; text without a code only at DEBUG or INFO; never a bare `print`.
- output: a line's label comes from `stdout.label()`; never a hand-padded literal.
- output: data a program reads (YAML, JSON, written paths, `results:`, `wrote:`, `identity:`, `took:`) and a child's relayed output stay plain stdout.
- output: an entry point parses `--log-level`, `-q` and `-v` through `lib/cryptobench/cryptobench/shared/log/flags.py`; it never sets `CRYPTOBENCH_LOG_LEVEL` itself.
- comments: none by default; a kept comment is at most two lines and names a non-obvious trap or constraint.
- comments: no KDoc or docstring essays, no author, date, ticket or changelog comments.
- comments: a change updates or deletes every comment it made untrue.

## Dependency rules
- rules: `tools/module-isolation/layers.yaml` holds the module edges, the handoff lists above, package cycles and forbidden package edges as data; a list change edits it and this guide together.
- lists: a handoff list names exact classes; a name with no class in its module fails the ArchUnit check with a stale_entry line.
- check: `tools/module-isolation/architecture` checks the compiled module classes with ArchUnit; `tools/module-isolation/handoff_check.py` checks androidTest and cli sources; `tools/module-isolation/names_check.py` checks file names, which ArchUnit cannot see; `.github/workflows/modules.yml` runs both.
- frozen: violations that predate the rules live in `tools/module-isolation/architecture/frozen/` and `tools/module-isolation/handoff-frozen.txt`; a new violation fails and never joins them.
- frozen: the stores only shrink: a fixed violation leaves its store in the same change (`-Darchunit.freeze.store.default.allowStoreUpdate=true`, `handoff_check.py --shrink`); both are empty by the end of H3.
