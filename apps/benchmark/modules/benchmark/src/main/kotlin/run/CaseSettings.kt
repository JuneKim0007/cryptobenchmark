package io.github.junekim0007.cryptobench.benchmark.run

import io.github.junekim0007.cryptobench.benchmark.run.energy.Energy
import io.github.junekim0007.cryptobench.preparation.measurement.BenchmarkCase
import io.github.junekim0007.cryptobench.settings.CpuSettings
import io.github.junekim0007.cryptobench.settings.HarnessSettings
import io.github.junekim0007.cryptobench.settings.Metric

data class CaseSettings(
    val iterations: Int?,
    val warmupIterations: Int?,
    val profiling: Profiling,
    val metrics: Set<Metric>,
    val energy: Energy = Energy.NONE,
    val cpu: CpuSettings? = null,
    val betweenSamples: BetweenSamples,
) {

    enum class Profiling { NONE, METHOD_TRACING, STACK_SAMPLING }

    // Paired with config's MeasurePass.BETWEEN_SAMPLES; the host's SampleCleaning always runs GC_AND_FINALIZERS.
    enum class BetweenSamples(val word: String) {
        GC_AND_FINALIZERS("gcAndFinalizers"), FINALIZERS("finalizers"), NONE("none");

        companion object {
            /** The pass's word, or without one (no pass, warm-up, dry run, check) none only where energy is measured. */
            fun of(word: String?, energy: Energy): BetweenSamples = when (word) {
                null -> if (energy.capture == Energy.Capture.MEASURED) NONE else GC_AND_FINALIZERS
                else -> entries.firstOrNull { it.word == word } ?: throw IllegalArgumentException("invalid: betweenSamples $word, expected one of ${entries.map { it.word }}")
            }
        }
    }

    companion object {

        fun of(case: BenchmarkCase): CaseSettings = of(case.harness, case.metrics)

        fun of(harness: HarnessSettings, metrics: Set<Metric>): CaseSettings =
            Energy.of(harness.energy).let { energy ->
                CaseSettings(harness.iterations, harness.warmupIterations, profilingOf(harness.profiling), metrics, energy, harness.cpu, BetweenSamples.of(null, energy))
            }

        private fun profilingOf(name: String?): Profiling = when (name) {
            null, "none" -> Profiling.NONE
            "MethodTracing" -> Profiling.METHOD_TRACING
            "StackSampling" -> Profiling.STACK_SAMPLING
            else -> throw IllegalArgumentException("invalid: profiling $name")
        }
    }
}
