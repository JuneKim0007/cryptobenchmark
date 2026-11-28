package io.github.junekim0007.cryptobench.benchmark

import io.github.junekim0007.cryptobench.benchmark.run.CaseSettings
import io.github.junekim0007.cryptobench.benchmark.run.CaseSettings.BetweenSamples
import io.github.junekim0007.cryptobench.benchmark.run.CaseSettings.Profiling
import io.github.junekim0007.cryptobench.benchmark.run.energy.Energy
import io.github.junekim0007.cryptobench.settings.EnergySettings
import io.github.junekim0007.cryptobench.settings.HarnessSettings
import io.github.junekim0007.cryptobench.settings.Metric
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class CaseSettingsTest {

    private val time = setOf(Metric.TIME)

    @Test
    fun theHarnessWordsBecomeSettings() {
        assertEquals(CaseSettings(50, 20, Profiling.METHOD_TRACING, time, betweenSamples = BetweenSamples.GC_AND_FINALIZERS), CaseSettings.of(HarnessSettings(50, 20, "MethodTracing"), time))
        assertEquals(Profiling.STACK_SAMPLING, CaseSettings.of(HarnessSettings(profiling = "StackSampling"), time).profiling)
        assertEquals(Profiling.NONE, CaseSettings.of(HarnessSettings(profiling = "none"), time).profiling)
    }

    @Test
    fun aWarmupOfZeroIsNotSupported() {
        val refused = assertThrows(IllegalArgumentException::class.java) { CaseSettings.of(HarnessSettings(warmupIterations = 0), time) }
        assertEquals("not_supported", refused.message!!.substringBefore(':'))
    }

    @Test
    fun aPassWordNamesWhatRunsBetweenSamplesAndWithoutOneOnlyAMeasuredCaseRunsNothing() {
        assertEquals(listOf(BetweenSamples.GC_AND_FINALIZERS, BetweenSamples.FINALIZERS, BetweenSamples.NONE),
            listOf("gcAndFinalizers", "finalizers", "none").map { BetweenSamples.of(it, Energy.NONE) })
        val measured = Energy.of(EnergySettings(capture = "measured"))
        assertEquals(BetweenSamples.FINALIZERS, BetweenSamples.of("finalizers", measured))
        assertEquals(BetweenSamples.NONE, BetweenSamples.of(null, measured))
        assertEquals(BetweenSamples.GC_AND_FINALIZERS, BetweenSamples.of(null, Energy.NONE))
        assertEquals(BetweenSamples.GC_AND_FINALIZERS, CaseSettings.of(HarnessSettings(), time).betweenSamples)
        assertEquals(BetweenSamples.NONE, CaseSettings.of(HarnessSettings(energy = EnergySettings(capture = "measured")), time).betweenSamples)
        val refused = assertThrows(IllegalArgumentException::class.java) { BetweenSamples.of("gc", Energy.NONE) }
        assertEquals("invalid: betweenSamples gc, expected one of [gcAndFinalizers, finalizers, none]", refused.message)
    }
}
