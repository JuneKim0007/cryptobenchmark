# config

```
apps/benchmark/modules/config/README.md : module summary and link to this index
apps/benchmark/modules/config/build.gradle : Kotlin/JVM 17 library; snakeyaml 2.3, :environment:contract, :settings, :records, :catalogue, :files (and its test fixtures) and :document; passes examples.update to tests
apps/benchmark/modules/config/docs/config.md : authored files: global.yaml, test sets, rules, overrides, groups
apps/benchmark/modules/config/docs/entry.md : an entry's variants and key source: values, precedence, notices, checks
apps/benchmark/modules/config/docs/generated.md : inventory.yaml, effective.yaml and report.yaml: build order, skips, warnings, errors
apps/benchmark/modules/config/docs/index.md : this map
apps/benchmark/modules/config/docs/layers.md : compositions: layers, merge rules, refusals, provenance
apps/benchmark/modules/config/example/config_capture_example.yaml : example input capture
apps/benchmark/modules/config/example/config_effective_example.yaml : expected effective output
apps/benchmark/modules/config/example/config_global_example.yaml : example input global settings; writes every key the global reader accepts, each with its comment
apps/benchmark/modules/config/example/config_inventory_example.yaml : expected inventory output
apps/benchmark/modules/config/example/config_report_example.yaml : expected report output
apps/benchmark/modules/config/example/config_testset_example.yaml : example input test set; writes every key the test-set reader accepts, each with its comment
apps/benchmark/modules/config/example/config_trial_example.yaml : example input trial
apps/benchmark/modules/config/src/main/kotlin/AuthoredFiles.kt : a global.yaml or composition, merged, and its test set through their parsers; nothing else read or written
apps/benchmark/modules/config/src/main/kotlin/Configuration.kt : facade: inventory, effective with its report, readEffective
apps/benchmark/modules/config/src/main/kotlin/effective/EffectiveBuilder.kt : global x test set x inventory x facts to EffectiveConfig; rules match through the names file with the inventory's aliases merged over it, alias_conflict warnings for rule names
apps/benchmark/modules/config/src/main/kotlin/effective/EffectiveDocument.kt : effective.yaml schema
apps/benchmark/modules/config/src/main/kotlin/effective/KeystoreRefusals.kt : a secure-only entry against the keystore trial's rows: sizes kept, coded refusals
apps/benchmark/modules/config/src/main/kotlin/effective/LocatedMatch.kt : Rule.matches(names, Inventory.Located)
apps/benchmark/modules/config/src/main/kotlin/effective/OverrideResolver.kt : merges applicable overrides into one EffectiveEntry; variants from overrides, includes, then the run
apps/benchmark/modules/config/src/main/kotlin/effective/ReportDocument.kt : report.yaml schema
apps/benchmark/modules/config/src/main/kotlin/effective/ShadowedSettings.kt : with run.passes set, one shadowed_setting warning per authored run or override harness.iterations; one per authored harness.energy.cooldownSeconds on a measured capture
apps/benchmark/modules/config/src/main/kotlin/effective/WarmupJobs.kt : run.warmup.jobs resolved to the effective entries they select
apps/benchmark/modules/config/src/main/kotlin/effective/dto/EffectiveConfig.kt : effective model; rejects an empty selection; run id from the capture name
apps/benchmark/modules/config/src/main/kotlin/effective/dto/EffectiveEntry.kt : one selected primitive's settings
apps/benchmark/modules/config/src/main/kotlin/effective/dto/EffectiveSource.kt : generatedFrom of effective.yaml, with the layers and each setting's source
apps/benchmark/modules/config/src/main/kotlin/effective/dto/EntryOrigin.kt : the test-set file and includes that selected an effective entry
apps/benchmark/modules/config/src/main/kotlin/effective/dto/Report.kt : run id, warnings and skips of one effective build
apps/benchmark/modules/config/src/main/kotlin/entry/EngineCatalog.kt : setup-catalog.yaml from the classpath root as EngineRows, read once
apps/benchmark/modules/config/src/main/kotlin/entry/EntryKeys.kt : per-primitive key names shared by test-set overrides and effective entries
apps/benchmark/modules/config/src/main/kotlin/entry/KeySource.kt : a key's written algorithm and provider checked against the inventory's generators, its backing against tee and strongbox
apps/benchmark/modules/config/src/main/kotlin/entry/Variants.kt : variants names, the [fixed] fallback and its notice, the asked paths a type runs, the secure_path_unavailable text
apps/benchmark/modules/config/src/main/kotlin/global/AnalysisDocument.kt : analysis section reader and writer
apps/benchmark/modules/config/src/main/kotlin/global/DefaultsDocument.kt : lib/cryptobench/cryptobench/shared/settings/defaults.yaml: run and analysis defaults as :config writes them, the energy capture and source a node without them gets
apps/benchmark/modules/config/src/main/kotlin/global/GlobalDocument.kt : global.yaml schema
apps/benchmark/modules/config/src/main/kotlin/global/PolicyDocument.kt : policy section reader and writer
apps/benchmark/modules/config/src/main/kotlin/global/ProvidersDocument.kt : providers section reader and writer; its bundled list read and written by contract's BundledProvider
apps/benchmark/modules/config/src/main/kotlin/global/RunDocument.kt : run section reader and writer
apps/benchmark/modules/config/src/main/kotlin/global/dto/AnalysisSettings.kt : analysis defaults and validation: charts, dir, statistic, display units
apps/benchmark/modules/config/src/main/kotlin/global/dto/GlobalConfig.kt : global model
apps/benchmark/modules/config/src/main/kotlin/global/dto/MeasurePass.kt : one run.passes entry and its key table (Section): name timing, energy or allocation, samples >= 1; energy's minWindowSeconds, default 5; betweenSamples, default none for energy, gcAndFinalizers otherwise
apps/benchmark/modules/config/src/main/kotlin/global/dto/Policy.kt : policy.onFailure, the :settings OnFailure
apps/benchmark/modules/config/src/main/kotlin/global/dto/ProviderSources.kt : providers section model: the bundled list as BundledProvider.parseList checked it
apps/benchmark/modules/config/src/main/kotlin/global/dto/RunSettings.kt : run defaults and validation
apps/benchmark/modules/config/src/main/kotlin/global/dto/Selection.kt : testSet and global excludes
apps/benchmark/modules/config/src/main/kotlin/global/dto/ThermalGate.kt : run.thermalGate key table (Section), defaults, the merge over them and its checks
apps/benchmark/modules/config/src/main/kotlin/global/dto/Warmup.kt : run.warmup defaults and validation: iterations, jobs
apps/benchmark/modules/config/src/main/kotlin/inventory/InventoryBuilder.kt : capture x trial to inventory
apps/benchmark/modules/config/src/main/kotlin/inventory/InventoryDocument.kt : inventory.yaml schema
apps/benchmark/modules/config/src/main/kotlin/inventory/InventorySourceDocument.kt : capture, trial, device block shared by both generated files
apps/benchmark/modules/config/src/main/kotlin/inventory/dto/Inventory.kt : inventory model with its build warnings; rejects two spellings of one canonical name (names file only); spellings: its entries' capture aliases
apps/benchmark/modules/config/src/main/kotlin/inventory/dto/InventoryEntry.kt : one observed primitive
apps/benchmark/modules/config/src/main/kotlin/inventory/dto/InventorySource.kt : inventory provenance
apps/benchmark/modules/config/src/main/kotlin/layers/LayerStack.kt : a composition's layers merged mappings by key with each leaf's layer; a plain file is a stack of one; nested layers refused
apps/benchmark/modules/config/src/main/kotlin/layers/Provenance.kt : generatedFrom.settings from the written sections and the stack; a parse failure named with its layer
apps/benchmark/modules/config/src/main/kotlin/source/CaptureView.kt : capture fields config uses: runtime, provider order, each service's aliases (CaptureSpellings); of() projects contract's CapturedEnvironment
apps/benchmark/modules/config/src/main/kotlin/source/FactsSource.kt : reads a discovery facts file as settings' Facts
apps/benchmark/modules/config/src/main/kotlin/source/TrialView.kt : trial fields config uses; of() projects contract's TrialReport
apps/benchmark/modules/config/src/main/kotlin/testset/RuleDocument.kt : rule {provider, type, name, group} reader and writer
apps/benchmark/modules/config/src/main/kotlin/testset/TestSetDocument.kt : test-set schema
apps/benchmark/modules/config/src/main/kotlin/testset/dto/Include.kt : one include: its rule and its variants
apps/benchmark/modules/config/src/main/kotlin/testset/dto/Override.kt : one override and its validation
apps/benchmark/modules/config/src/main/kotlin/testset/dto/Rule.kt : rule matching through the names it is given (the merged names), and specificity
apps/benchmark/modules/config/src/main/kotlin/testset/dto/TestSet.kt : test-set model
apps/benchmark/modules/config/src/main/kotlin/yaml/ProviderTree.kt : provider to type to name map, both directions
apps/benchmark/modules/config/src/test/kotlin/AlgorithmNamesTest.kt : document's AlgorithmNames: the cases shared with perf-repair (tests/contracts/catalogue/name-index-cases.yaml), every catalogued spelling, key types, linkage refusals, inventory duplicates, rule names
apps/benchmark/modules/config/src/test/kotlin/AuthoredFilesTest.kt : a typo key or a bad providers.bundled stops the parse-only read
apps/benchmark/modules/config/src/test/kotlin/BesideAuthoredParityTest.kt : tests/contracts/documents/beside-authored.json: Beside.authored gives each stated test-set path text; Python's paths.beside the same location
apps/benchmark/modules/config/src/test/kotlin/BundledCasesParityTest.kt : tests/contracts/documents/bundled-cases.json: the providers section and its bundled entries, read as GlobalDocument reads them, each refused with its code or accepted; Python's bundled.entries the same
apps/benchmark/modules/config/src/test/kotlin/CaptureLayerTest.kt : tests/contracts/catalogue/name-layers-cases.yaml as Python reads it; rule names through the merged names: a device-only alias, name_conflict, alias_conflict
apps/benchmark/modules/config/src/test/kotlin/CommittedConfigTest.kt : committed config/ files parse
apps/benchmark/modules/config/src/test/kotlin/ConfigurationTest.kt : facade tests
apps/benchmark/modules/config/src/test/kotlin/ContractsTest.kt : config's global and effective examples, tests/contracts/ facts and scalars read to their .json values; name-index.yaml resolves as Python resolves it; the duplicate-key refusal and exponent read
apps/benchmark/modules/config/src/test/kotlin/DefaultsFileTest.kt : lib/cryptobench/cryptobench/shared/settings/defaults.yaml is what DefaultsDocument writes; -Dexamples.update rewrites it
apps/benchmark/modules/config/src/test/kotlin/DocumentFixture.kt : built documents shared by the schema tests
apps/benchmark/modules/config/src/test/kotlin/DocumentRoundTripTest.kt : every document round-trips; schemaVersion stamp and check
apps/benchmark/modules/config/src/test/kotlin/EffectiveBuilderTest.kt : selection, policy and facts tests
apps/benchmark/modules/config/src/test/kotlin/EffectiveConfigTest.kt : run id tests
apps/benchmark/modules/config/src/test/kotlin/ExampleCoverageTest.kt : every key the global and test-set readers accept is in an example with a comment on its line; keys found by probing each mapping with an unknown key
apps/benchmark/modules/config/src/test/kotlin/ExampleFilesTest.kt : example inputs must produce the committed outputs
apps/benchmark/modules/config/src/test/kotlin/Fixtures.kt : shared test fixtures
apps/benchmark/modules/config/src/test/kotlin/GlobalDocumentTest.kt : global.yaml analysis section tests
apps/benchmark/modules/config/src/test/kotlin/InventoryBuilderTest.kt : inventory tests
apps/benchmark/modules/config/src/test/kotlin/KeystoreRefusalsTest.kt : refused keystore rows as config skips, refused sizes dropped, rows the trial lacks kept, a trial without the section refused
apps/benchmark/modules/config/src/test/kotlin/LayerStackTest.kt : the merge, passes pass by pass, layer refusals, a composition of the example writes the plain effective apart from generatedFrom
apps/benchmark/modules/config/src/test/kotlin/MalformedDocumentsTest.kt : malformed documents refused by name
apps/benchmark/modules/config/src/test/kotlin/OverrideResolverTest.kt : override precedence tests
apps/benchmark/modules/config/src/test/kotlin/PassOrderTest.kt : run.passOrder: the passes that run and their order, its refusals named with their layer, the not-run label, never in effective.yaml, an energy overlay equal to its flat file
apps/benchmark/modules/config/src/test/kotlin/PathsAndKeySourceTest.kt : variants precedence, fallback, notFixed and secure notices, a trial-failed generator on the secure path, a written key source and backing checked
apps/benchmark/modules/config/src/test/kotlin/RuleTest.kt : rule matching tests
apps/benchmark/modules/config/src/test/kotlin/WarmupJobsTest.kt : warm-up jobs resolved to entries; nothing selected turns it off
```
