package io.github.junekim0007.cryptobench.config

import io.github.junekim0007.cryptobench.config.global.dto.RunSettings
import io.github.junekim0007.cryptobench.document.YamlCodec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** RunSettings over tests/contracts/documents/run-limits.yaml, the cases lib effective_view refuses alike. */
class RunSettingsTest {

    private fun settings(key: String, value: Int): RunSettings = when (key) {
        "resumeBlockRuns" -> RunSettings(orderSeed = 1, resumeBlockRuns = value)
        "energyIdleSeconds" -> RunSettings(orderSeed = 1, energyIdleSeconds = value)
        else -> throw IllegalArgumentException("no case for $key")
    }

    @Test
    @Suppress("UNCHECKED_CAST")
    fun eachLimitIsRefusedAsPythonRefusesIt() {
        val file = listOf("../../../../tests/contracts/documents", "../../../tests/contracts/documents").map { File(it, "run-limits.yaml") }.first { it.isFile }
        for (case in YamlCodec.DOCUMENT.load(file.readText())["cases"] as List<Map<String, Any?>>) {
            val refused = case["refused"] as String?
            val built = runCatching { settings(case["key"] as String, case["value"] as Int) }
            if (refused == null) assertTrue(case["id"].toString(), built.isSuccess)
            else assertEquals(case["id"].toString(), true, built.exceptionOrNull()?.message?.startsWith(refused))
        }
    }
}
