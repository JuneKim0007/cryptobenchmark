package io.github.junekim0007.cryptobench

import androidx.test.platform.app.InstrumentationRegistry
import io.github.junekim0007.cryptobench.benchmark.run.CaseSettings
import io.github.junekim0007.cryptobench.benchmark.run.energy.Energy
import io.github.junekim0007.cryptobench.settings.Metric

/** The pass the host names (run.passes), its samples and what runs between them, over a case's own settings; no pass argument keeps the settings as they are. */
object PassArguments {
    // Paired with lib/cryptobench/cryptobench/stages/measurement/session/passes.py PASS_ARGUMENT, SAMPLES_ARGUMENT and BETWEEN_SAMPLES_ARGUMENT.
    const val PASS = "cryptobench.pass"
    const val SAMPLES = "cryptobench.samples"
    const val BETWEEN_SAMPLES = "cryptobench.betweenSamples"
    private const val ENERGY = "energy"
    private const val ALLOCATION = "allocation"

    private val pass: String? get() = InstrumentationRegistry.getArguments().getString(PASS)

    val countsAllocations: Boolean get() = pass == ALLOCATION

    fun applied(settings: CaseSettings): CaseSettings {
        val named = pass ?: return settings
        val arguments = InstrumentationRegistry.getArguments()
        val samples = arguments.getString(SAMPLES)?.toInt() ?: settings.iterations
        val energy = if (named == ENERGY) settings.energy else settings.energy.copy(capture = Energy.Capture.NONE)
        return settings.copy(
            iterations = samples,
            energy = energy,
            metrics = when (named) {
                ENERGY -> setOf(Metric.TIME)
                ALLOCATION -> setOf(Metric.TIME, Metric.ALLOCATION)
                else -> settings.metrics
            },
            betweenSamples = CaseSettings.BetweenSamples.of(arguments.getString(BETWEEN_SAMPLES), energy),
        )
    }
}
