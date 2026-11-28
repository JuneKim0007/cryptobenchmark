package io.github.junekim0007.cryptobench.benchmark.run

import io.github.junekim0007.cryptobench.benchmark.run.energy.Energy
import io.github.junekim0007.cryptobench.preparation.measurement.BenchmarkCase
import io.github.junekim0007.cryptobench.settings.CpuSettings
import io.github.junekim0007.cryptobench.settings.HarnessSettings
import io.github.junekim0007.cryptobench.settings.Metric
import io.github.junekim0007.cryptobench.settings.PassSettings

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

    // One entry per PassSettings.BETWEEN_SAMPLES word; the host's SampleCleaning always runs GC_AND_FINALIZERS.
    enum class BetweenSamples {
        GC_AND_FINALIZERS, FINALIZERS, NONE;

        companion object {
            private val BY_WORD: Map<String, BetweenSamples> =
                PassSettings.BETWEEN_SAMPLES.associateWith { valueOf(it.replace(Regex("([a-z])([A-Z])"), "$1_$2").uppercase()) }

            /** The pass's word, or without one (no pass, warm-up, dry run, check) none only where energy is measured. */
            fun of(word: String?, energy: Energy): BetweenSamples = when (word) {
                null -> if (energy.capture == Energy.Capture.MEASURED) NONE else GC_AND_FINALIZERS
                else -> BY_WORD[word] ?: throw IllegalArgumentException("invalid: betweenSamples $word, expected one of ${PassSettings.BETWEEN_SAMPLES}")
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
