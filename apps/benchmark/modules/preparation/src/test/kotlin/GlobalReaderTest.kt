package io.github.junekim0007.cryptobench.preparation

import io.github.junekim0007.cryptobench.preparation.global.GlobalReader
import io.github.junekim0007.cryptobench.preparation.inbound.InboundFile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class GlobalReaderTest {

    private fun global(text: String = EffectiveFixture.TEXT) = GlobalReader.read(InboundFile.read("effective.yaml", text))

    @Test
    fun namesAChoiceOutsideTheEnum() {
        assertEquals("unknown_onFailure",
            assertThrows(IllegalArgumentException::class.java) { global(EffectiveFixture.TEXT.replace("onFailure: skip", "onFailure: retry")) }.message!!.substringBefore(':'))
    }

    @Test
    fun anUnknownPhaseIsRefused() {
        assertEquals("unknown_phase: COLD, one of [WARM]",
            assertThrows(IllegalArgumentException::class.java) { global(EffectiveFixture.TEXT.replace("  phases: [WARM]\n", "  phases: [COLD]\n")) }.message)
    }

    /** Config owns the run value rules: preparation reads an empty inputSizes and processRepetitions 0 as written. */
    @Test
    fun runValuesConfigWouldRefuseAreReadAsWritten() {
        assertEquals(emptyList<Int>(), global(EffectiveFixture.TEXT.replace("  inputSizes: [1024]\n", "  inputSizes: []\n")).inputSizes)
        assertEquals(0, global(EffectiveFixture.TEXT.replace("  processRepetitions: 3\n", "  processRepetitions: 0\n")).processRepetitions)
    }

    /** A typo in run or policy, or a key no run has (isolation), is refused as :config refuses it. */
    @Test
    fun anUnknownRunOrPolicyKeyIsRefused() {
        fun rejection(text: String) = assertThrows(IllegalArgumentException::class.java) { global(text) }.message!!
        assertTrue(rejection(EffectiveFixture.TEXT.replace("  seed: 0\n", "  seed: 0\n  inputsizes: [1]\n")).startsWith("unknown_keys: run [inputsizes],"))
        assertTrue(rejection(EffectiveFixture.TEXT.replace("policy: {onFailure: skip}", "policy: {onFailure: skip, retry: 1}")).startsWith("unknown_keys: policy [retry],"))
        assertTrue(rejection(EffectiveFixture.TEXT.replace("  seed: 0\n", "  seed: 0\n  isolation: case\n")).startsWith("unknown_keys: run [isolation],"))
    }
}
