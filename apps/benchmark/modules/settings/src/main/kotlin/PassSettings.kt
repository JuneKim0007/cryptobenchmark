package io.github.junekim0007.cryptobench.settings

/** run.passes.<pass>.betweenSamples: a forced GC then the finalizers, or nothing; config reads and benchmark maps these words. */
object PassSettings {
    const val GC_AND_FINALIZERS = "gcAndFinalizers"
    const val NONE = "none"

    val BETWEEN_SAMPLES: List<String> = listOf(GC_AND_FINALIZERS, NONE)
}
