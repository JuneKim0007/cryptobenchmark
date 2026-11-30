package io.github.junekim0007.cryptobench.config

import io.github.junekim0007.cryptobench.config.global.dto.DeviceCheck
import io.github.junekim0007.cryptobench.config.global.dto.DeviceState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** deviceState: a named check's action and its own value key; no defaults, so an absent block or check is nothing. */
class DeviceStateTest {

    private fun refusal(document: Map<String, Any>): String? =
        assertThrows(IllegalArgumentException::class.java) { DeviceState.parse(document, "deviceState") }.message

    @Test
    fun aCheckReadsItsActionAndValue() {
        val parsed = DeviceState.parse(mapOf("battery" to mapOf("action" to "refuse", "minPercent" to 95), "airplane" to mapOf("action" to "record")), "deviceState")
        assertEquals(mapOf("battery" to DeviceCheck("refuse", minPercent = 95), "airplane" to DeviceCheck("record")), parsed.checks)
        assertEquals(mapOf("battery" to mapOf("action" to "refuse", "minPercent" to 95), "airplane" to mapOf("action" to "record")), DeviceState.of(parsed))
    }

    @Test
    fun anActionWithoutItsValueAnUnknownCheckAnotherChecksKeyAndABadWordAreRefused() {
        assertEquals("missing_field: deviceState.phoneFree.minGb", refusal(mapOf("phoneFree" to mapOf("action" to "refuse"))))
        assertEquals("unknown_keys: deviceState [wifi], known ${DeviceState.CHECKS.keys.toList()}", refusal(mapOf("wifi" to mapOf("action" to "warn"))))
        assertEquals("unknown_keys: deviceState.battery [want], known [action, minPercent]", refusal(mapOf("battery" to mapOf("action" to "warn", "want" to "enabled"))))
        assertEquals("invalid: deviceState.screen.want enabled, one of [awake, asleep]", refusal(mapOf("screen" to mapOf("action" to "warn", "want" to "enabled"))))
        assertEquals("missing_field: deviceState.airplane.action", refusal(mapOf("airplane" to mapOf("want" to "enabled"))))
        assertEquals("invalid: deviceState.airplane.action refuze, one of [refuse, warn, record]", refusal(mapOf("airplane" to mapOf("action" to "refuze", "want" to "enabled"))))
    }
}
