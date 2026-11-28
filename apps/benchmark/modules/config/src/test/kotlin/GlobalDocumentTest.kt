package io.github.junekim0007.cryptobench.config

import io.github.junekim0007.cryptobench.config.effective.EffectiveBuilder
import io.github.junekim0007.cryptobench.config.effective.EffectiveDocument
import io.github.junekim0007.cryptobench.config.global.GlobalDocument
import io.github.junekim0007.cryptobench.config.global.dto.AnalysisSettings
import io.github.junekim0007.cryptobench.contract.bundled.BundledProvider
import io.github.junekim0007.cryptobench.config.global.dto.MeasurePass
import io.github.junekim0007.cryptobench.config.global.dto.StartMargin
import io.github.junekim0007.cryptobench.config.global.dto.ThermalGate
import io.github.junekim0007.cryptobench.config.global.dto.Warmup
import io.github.junekim0007.cryptobench.document.YamlCodec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** What global.yaml reads: the defaults that change what a run measures, its refusals, and the path to the effective file. */
class GlobalDocumentTest {

    private val fixture = DocumentFixture()
    private val codec = fixture.codec
    private val inventory = fixture.inventory
    private val testSet = fixture.testSet

    private val head = "schemaVersion: 1\nselection: {testSet: testsets/default_predefined.yaml}\n"

    private fun global(text: String) = GlobalDocument.parse(codec.load(Fixtures.seeded(head + text)))

    private fun run(text: String) = global(text).run

    private fun effective(chosen: io.github.junekim0007.cryptobench.config.global.dto.GlobalConfig) = EffectiveDocument.parse(codec.load(YamlCodec.DOCUMENT.dump(EffectiveDocument.of(
        EffectiveBuilder().build(chosen, testSet, inventory, EffectiveBuilder.Files("global.yaml", "testsets/default_predefined.yaml", "inventory.yaml"))))))

    @Test
    fun aMissingRunSectionOrKeyKeepsDefaults() {
        assertEquals(listOf(1024), run("").inputSizes)
        val partial = run("run: {processRepetitions: 3}\n")
        assertEquals(3, partial.processRepetitions)
        assertEquals(listOf(1024), partial.inputSizes)
    }

    /** A changed default changes every number of a later run without a config change. */
    @Test
    fun whatARunMeasuresWhenNothingIsSaid() {
        val run = run("")
        assertEquals(null, run.thermalGate)
        assertEquals(listOf("fixed", "notFixed", "secure"), run.variants)
        assertEquals(Warmup(10, emptyList()), run.warmup)
        assertEquals(emptyList<MeasurePass>(), run.passes)
        assertEquals(120, run.energyIdleSeconds)
        assertEquals(10, run.resumeBlockRuns)
    }

    @Test
    fun everyRunSettingSurvivesTheFile() {
        val written = run("""
            run:
              metrics: [TIME, ALLOCATION]
              variants: [notFixed]
              thermalThrottleSleepSeconds: 30
              caseCooldownSeconds: 20
              energyIdleSeconds: 60
              resumeBlockRuns: 1
              warmup: {iterations: 0, jobs: [{type: MessageDigest, name: SHA-256}], cases: 2}
              passes: {timing: {samples: 3}, allocation: {samples: 2}}
        """.trimIndent() + "\n")
        assertEquals(listOf(MeasurePass("timing", 3), MeasurePass("allocation", 2)), written.passes)
        assertEquals(60, written.energyIdleSeconds)
        assertEquals(1, written.resumeBlockRuns)
        assertEquals(2, written.warmup.cases)
        assertEquals(written, GlobalDocument.parse(codec.load(YamlCodec.DOCUMENT.dump(GlobalDocument.of(global("").copy(run = written))))).run)
    }

    @Test
    fun anOrderSeedIsReadAndWritten() {
        val written = run("run: {orderSeed: 20261115}\n")
        assertEquals(20261115L, written.orderSeed)
        assertEquals(written, GlobalDocument.parse(codec.load(YamlCodec.DOCUMENT.dump(GlobalDocument.of(global("").copy(run = written))))).run)
    }

    /** Every run, host included, names its order (decision 39.8). */
    @Test
    fun anAbsentOrderSeedIsRefused() {
        listOf(head, head + "run: {processRepetitions: 3}\n").forEach { text ->
            val message = assertThrows(text, IllegalArgumentException::class.java) { GlobalDocument.parse(codec.load(text)) }.message!!
            assertEquals("missing_field: run.orderSeed", message)
        }
    }

    @Test
    fun aGateCanBeWrittenAndSwitchedOff() {
        val written = run("run: {thermalGate: {temperatureKeptCelsius: 36.0}}\n")
        assertEquals(ThermalGate.DEFAULTS.copy(temperatureKeptCelsius = 36.0), written.thermalGate)
        assertEquals(written, GlobalDocument.parse(codec.load(YamlCodec.DOCUMENT.dump(GlobalDocument.of(global("").copy(run = written))))).run)
        assertEquals(null, run("run: {}\n").thermalGate)
    }

    @Test
    fun aBadRunSettingIsRefusedByItsCode() {
        listOf(
            "run: {isolation: case}\n" to "unknown_keys: run [isolation]",
            "run: {phases: [COLD]}\n" to "unknown_phase: COLD, one of [WARM]",
            "run: {inputSizes: [64, 64]}\n" to "duplicate: inputSizes [64, 64]",
            "run: {processRepetitions: 0}\n" to "not_positive: processRepetitions 0",
            "run: {thermalThrottleSleepSeconds: -1}\n" to "negative: thermalThrottleSleepSeconds",
            "run: {caseCooldownSeconds: -1}\n" to "negative: caseCooldownSeconds",
            "run: {energyIdleSeconds: 0}\n" to "not_positive: energyIdleSeconds",
            "run: {energyIdleSeconds: -5}\n" to "not_positive: energyIdleSeconds",
            "run: {resumeBlockRuns: 0}\n" to "not_positive: resumeBlockRuns 0",
            "run: {warmup: {iterations: -1}}\n" to "negative: run.warmup.iterations",
            "run: {warmup: {cases: 0}}\n" to "not_positive: run.warmup.cases 0",
            "run: {thermalGate: {}}\n" to "missing_field: run.thermalGate.temperatureKeptCelsius",
            "run: {thermalGate: {temperatureKeptCelsius: 36.0, pollSeconds: 1.5}}\n" to "not_whole: pollSeconds 1.5 at run.thermalGate",
            "run: {thermalGate: {temperatureKeptCelsius: 36.0, pollSeconds: 0}}\n" to "not_positive: run.thermalGate.pollSeconds",
            "run: {thermalGate: {temperatureKeptCelsius: 36.0, cooldownMinutes: 3}}\n" to "unknown_keys: run.thermalGate [cooldownMinutes]",
            "run: {thermalGate: {temperatureKeptCelsius: 36.0, onDiscardLimit: nope}}\n" to "invalid: run.thermalGate.onDiscardLimit",
            "run: {thermalGate: {temperatureKeptCelsius: 36.0, margin: 3}}\n" to "unknown_keys: run.thermalGate [margin]",
            "run: {passes: {timing: {samples: 1}, speed: {samples: 1}}}\n" to "invalid: run.passes.speed",
            "run: {passes: {timing: {samples: 0}}}\n" to "not_positive: run.passes.timing.samples",
            "run: {passes: {timing: {}}}\n" to "missing_field: run.passes.timing.samples",
            "run: {passes: {timing: {samples: 5}, energy: ~}}\n" to "wrong_type: run.passes.energy, expected a pass entry; null deletes nothing",
            "run: {passes: {timing: {samples: 1, sample: 2}}}\n" to "unknown_keys: run.passes.timing [sample]",
            "run: {metrics: [TIME, ALLOCATION], passes: {energy: {samples: 5}, allocation: {samples: 5}}}\n" to "missing_pass: run.passes [energy, allocation]",
            "run: {passes: {timing: {samples: 1}, allocation: {samples: 1}}}\n" to "pass_without_metric: run.passes.allocation",
            "run: {passes: {timing: {samples: 1, minWindowSeconds: 5}}}\n" to "not_supported: run.passes.timing.minWindowSeconds",
            "run: {passes: {energy: {samples: 1, minWindowSeconds: 0}}}\n" to "not_positive: run.passes.energy.minWindowSeconds",
        ).forEach { (text, code) ->
            val message = assertThrows(text, IllegalArgumentException::class.java) { run(text) }.message!!
            assertTrue(message, message.startsWith(code))
        }
    }

    /** A pass gate is merged key by key over the run's resolved gate; a pass that writes none inherits, and nothing is written for it. */
    @Test
    fun aPassGateOverridesTheRunGateKeyByKey() {
        val text = "run: {thermalGate: {temperatureKeptCelsius: 36.0, pollSeconds: 40}, passes: {timing: {samples: 5}, " +
            "energy: {samples: 5, caseCooldownSeconds: 5, thermalGate: {temperatureKeptCelsius: 35.0, startMargin: {initialCelsius: 0.5}}}}}\n"
        val run = run(text)
        val (timing, energy) = run.passes
        assertEquals(null to null, timing.thermalGate to timing.caseCooldownSeconds)
        val margin = StartMargin.DEFAULTS.copy(initialCelsius = 0.5)
        assertEquals(run.thermalGate!!.copy(temperatureKeptCelsius = 35.0, startMargin = margin), energy.thermalGate)
        assertEquals(40 to 5, energy.thermalGate!!.pollSeconds to energy.caseCooldownSeconds)
        assertEquals(run, GlobalDocument.parse(codec.load(YamlCodec.DOCUMENT.dump(GlobalDocument.of(global(text))))).run)
        @Suppress("UNCHECKED_CAST")
        val passes = (GlobalDocument.of(global(text))["run"] as Map<String, Any>)["passes"] as Map<String, Map<String, Any>>
        assertEquals(listOf(listOf("samples", "betweenSamples"), listOf("samples", "minWindowSeconds", "betweenSamples", "thermalGate", "caseCooldownSeconds")),
            passes.values.map { it.keys.toList() })
        assertEquals(ThermalGate.GATE.names, (passes.getValue("energy")["thermalGate"] as Map<*, *>).keys.toList())
    }

    /** With no run gate the pass gate merges over the defaults, so it must name its kept temperature; null in a pass is absent. */
    @Test
    fun aPassGateWithoutARunGateNeedsItsKeptTemperature() {
        val alone = run("run: {passes: {energy: {samples: 5, thermalGate: {temperatureKeptCelsius: 35.0}}}}\n")
        assertEquals(null, alone.thermalGate)
        assertEquals(ThermalGate.DEFAULTS.copy(temperatureKeptCelsius = 35.0), alone.passes.single().thermalGate)
        assertEquals(null, run("run: {thermalGate: {temperatureKeptCelsius: 36.0}, passes: {energy: {samples: 5, thermalGate: null}}}\n").passes.single().thermalGate)
        listOf(
            "run: {passes: {energy: {samples: 5, thermalGate: {pollSeconds: 20}}}}\n" to "missing_field: run.passes.energy.thermalGate.temperatureKeptCelsius",
            "run: {thermalGate: {temperatureKeptCelsius: 36.0, pollTerminateSeconds: 20}, passes: {energy: {samples: 5, thermalGate: {pollSeconds: 30}}}}\n" to
                "invalid: run.passes.energy.thermalGate.pollTerminateSeconds 20, below pollSeconds 30",
            "run: {passes: {energy: {samples: 5, thermalGate: {temperatureKeptCelsius: 35.0, margin: 1}}}}\n" to "unknown_keys: run.passes.energy.thermalGate [margin]",
            "run: {passes: {energy: {samples: 5, caseCooldownSeconds: -1}}}\n" to "negative: run.passes.energy.caseCooldownSeconds -1",
        ).forEach { (text, code) ->
            val message = assertThrows(text, IllegalArgumentException::class.java) { run(text) }.message!!
            assertTrue(message, message.startsWith(code))
        }
    }

    /** A single pass is its own merge base, so an energy-only run needs no timing pass. */
    @Test
    fun aSinglePassNeedsNoTimingPass() {
        assertEquals(listOf("energy"), run("run: {passes: {energy: {samples: 5}}}\n").passes.map { it.name })
    }

    /** The energy pass always carries its minimum window: 5 s unless set, and written either way. */
    @Test
    fun anEnergyPassKeepsAMinimumWindowOfFiveSecondsUnlessSet() {
        assertEquals(listOf(5, 8), listOf("", ", minWindowSeconds: 8").map { run("run: {passes: {energy: {samples: 5$it}}}\n").passes.single().minWindowSeconds })
        val written = GlobalDocument.of(global("run: {passes: {energy: {samples: 5}}}\n"))
        @Suppress("UNCHECKED_CAST")
        assertEquals(mapOf("energy" to mapOf("samples" to 5, "minWindowSeconds" to 5, "betweenSamples" to "none")), (written["run"] as Map<String, Any>)["passes"])
    }

    /** Between samples the energy pass runs nothing and every other pass forces a GC and the finalizers; any pass may set either, written either way. */
    @Test
    fun eachPassKeepsItsOwnBetweenSamplesUnlessSet() {
        val defaults = run("run: {metrics: [TIME, ALLOCATION], passes: {timing: {samples: 5}, energy: {samples: 5}, allocation: {samples: 5}}}\n").passes
        assertEquals(listOf("gcAndFinalizers", "none", "gcAndFinalizers"), defaults.map { it.betweenSamples })
        val set = run("run: {passes: {timing: {samples: 5, betweenSamples: none}, energy: {samples: 5, betweenSamples: gcAndFinalizers}}}\n")
        assertEquals(listOf("none", "gcAndFinalizers"), set.passes.map { it.betweenSamples })
        @Suppress("UNCHECKED_CAST")
        val written = (GlobalDocument.of(global("run: {passes: {timing: {samples: 5}}}\n"))["run"] as Map<String, Any>)["passes"]
        assertEquals(mapOf("timing" to mapOf("samples" to 5, "betweenSamples" to "gcAndFinalizers")), written)
        assertEquals(set, GlobalDocument.parse(codec.load(YamlCodec.DOCUMENT.dump(GlobalDocument.of(global("").copy(run = set))))).run)
        listOf(
            "run: {passes: {energy: {samples: 5, betweenSamples: gc}}}\n" to "invalid: run.passes.energy.betweenSamples gc",
            "run: {passes: {energy: {samples: 5, betweenSamples: off}}}\n" to "invalid: betweenSamples false",
            "run: {passes: {energy: {samples: 5, betweenSamples: 1}}}\n" to "wrong_type: betweenSamples expects text",
        ).forEach { (text, code) ->
            val message = assertThrows(text, IllegalArgumentException::class.java) { run(text) }.message!!
            assertTrue(message, message.startsWith(code))
        }
    }

    /** No charts line means every chart; naming some turns the rest off; an empty list writes the summary only. */
    @Test
    fun theChartListDefaultsToAllAndNamingSomeTurnsTheRestOff() {
        assertEquals(AnalysisSettings.Chart.entries.toList(), global("").analysis.charts)
        assertEquals(listOf(AnalysisSettings.Chart.IQR_BARS, AnalysisSettings.Chart.STABILITY), global("analysis: {charts: [iqrBars, stability]}\n").analysis.charts)
        assertEquals(emptyList<AnalysisSettings.Chart>(), global("analysis: {charts: []}\n").analysis.charts)
    }

    /** The statistic, units and folder are frozen into effective.yaml, where the tools read them. */
    @Test
    fun theAnalysisChoiceTravelsToTheEffectiveFile() {
        val chosen = GlobalDocument.parse(codec.load(Fixtures.GLOBAL +
            "analysis: {statistic: {headline: MEDIAN, meanUpToCovPercent: 2.5}, units: {latency: us, throughput: ops/s}, dir: out/charts/<run-id>}\n"))
        assertEquals(AnalysisSettings.Headline.MEDIAN, chosen.analysis.statistic.headline)
        assertEquals(AnalysisSettings.Units(AnalysisSettings.LatencyUnit.US, AnalysisSettings.ThroughputUnit.OPS_PER_SECOND), chosen.analysis.units)
        assertEquals(chosen.analysis, effective(chosen).analysis)
    }

    /** A bundled provider list is optional; written, it travels unchanged to effective.yaml for the build and the device. */
    @Test
    fun bundledProvidersAreOptionalAndTravelToTheEffectiveFile() {
        assertEquals(emptyList<BundledProvider>(), GlobalDocument.parse(codec.load(Fixtures.GLOBAL)).providers.bundled)
        val bundled = GlobalDocument.parse(codec.load(Fixtures.GLOBAL + "providers:\n  bundled:\n  - {artifact: 'g:n:1', create: 'a.b.P#newProvider', alias: P2}\n  - {artifact: 'h:m:2', create: a.b.Q}\n"))
        assertEquals(listOf(BundledProvider("g:n:1", "a.b.P#newProvider", "P2"), BundledProvider("h:m:2", "a.b.Q")), bundled.providers.bundled)
        assertEquals(bundled.providers.bundled, effective(bundled).bundledProviders)
    }
}
