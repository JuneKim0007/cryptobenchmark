package io.github.junekim0007.cryptobench.config.global.dto

import io.github.junekim0007.cryptobench.settings.Leaf
import io.github.junekim0007.cryptobench.settings.Section
import io.github.junekim0007.cryptobench.settings.Values

// deviceState, absent is none: a check the run's config names is judged by its action and value; any other is recorded, never judged (no defaults).
// Words, not on/off: YAML 1.1 reads those as booleans.
data class DeviceCheck(
    val action: String? = null,
    val want: String? = null,
    val value: Int? = null,
    val minPercent: Int? = null,
    val minGb: Double? = null,
    val max: Int? = null,
)

data class DeviceState(val checks: Map<String, DeviceCheck> = emptyMap()) {

    companion object {
        val ACTIONS = listOf("refuse", "warn", "record")

        // each check's value key and, for a want, its words; paired with lib/cryptobench/cryptobench/shared/device/state.py CHECKS
        val CHECKS: Map<String, Pair<String, List<String>>> = linkedMapOf(
            "airplane" to ("want" to listOf("enabled", "disabled")), "acPower" to ("want" to listOf("enabled", "disabled")), "battery" to ("minPercent" to emptyList()),
            "brightness" to ("value" to emptyList()), "adaptiveBrightness" to ("want" to listOf("enabled", "disabled")), "stayAwake" to ("want" to listOf("enabled", "disabled")),
            "screen" to ("want" to listOf("awake", "asleep")), "phoneFree" to ("minGb" to emptyList()), "hostFree" to ("minGb" to emptyList()),
            "perfetto" to ("max" to emptyList()), "appRunning" to ("want" to listOf("enabled", "disabled")),
        )

        private val CHECK: Section<DeviceCheck> = Section(DeviceCheck(), "") {
            listOf(
                Leaf("action", Values.text(ACTIONS), { it.action }, { o, v -> o.copy(action = v) }),
                Leaf("want", Values.text(CHECKS.values.flatMap { it.second }.distinct()), { it.want }, { o, v -> o.copy(want = v) }),
                Leaf("value", Values.whole, { it.value }, { o, v -> o.copy(value = v) }),
                Leaf("minPercent", Values.whole, { it.minPercent }, { o, v -> o.copy(minPercent = v) }),
                Leaf("minGb", Values.decimal, { it.minGb }, { o, v -> o.copy(minGb = v) }),
                Leaf("max", Values.whole, { it.max }, { o, v -> o.copy(max = v) }),
            )
        }

        /** Each named check: its action, and its own value key unless it only records; any other key or check is refused. */
        fun parse(document: Map<String, Any>, path: String): DeviceState {
            val unknown = document.keys.filter { it !in CHECKS }
            require(unknown.isEmpty()) { "unknown_keys: $path $unknown, known ${CHECKS.keys.toList()}" }
            return DeviceState(document.mapValues { (name, block) ->
                val at = "$path.$name"
                @Suppress("UNCHECKED_CAST")
                val fields = block as? Map<String, Any> ?: throw IllegalArgumentException("wrong_type: $at, expected a mapping")
                val (valueKey, words) = CHECKS.getValue(name)
                val extra = fields.keys.filter { it != "action" && it != valueKey }
                require(extra.isEmpty()) { "unknown_keys: $at $extra, known [action, $valueKey]" }
                val check = CHECK.read(fields, at)
                val action = check.action ?: throw IllegalArgumentException("missing_field: $at.action")
                require(action in ACTIONS) { "invalid: $at.action $action, one of $ACTIONS" }
                if (action != "record") require(fields.containsKey(valueKey)) { "missing_field: $at.$valueKey" }
                require(words.isEmpty() || check.want == null || check.want in words) { "invalid: $at.want ${check.want}, one of $words" }
                check
            })
        }

        fun of(value: DeviceState): Map<String, Any> = value.checks.mapValuesTo(linkedMapOf()) { (_, check) -> CHECK.write(check) }
    }
}
