package io.github.junekim0007.cryptobench.config.global

import io.github.junekim0007.cryptobench.config.global.dto.AnalysisSettings
import io.github.junekim0007.cryptobench.config.global.dto.DeviceState
import io.github.junekim0007.cryptobench.config.global.dto.MeasurePass
import io.github.junekim0007.cryptobench.config.global.dto.GlobalConfig
import io.github.junekim0007.cryptobench.config.global.dto.Policy
import io.github.junekim0007.cryptobench.config.global.dto.ProviderSources
import io.github.junekim0007.cryptobench.config.global.dto.Selection
import io.github.junekim0007.cryptobench.config.testset.RuleDocument
import io.github.junekim0007.cryptobench.document.versioned.DocumentHandler
import io.github.junekim0007.cryptobench.document.SchemaVersion
import io.github.junekim0007.cryptobench.document.DocumentFields.expectKeys
import io.github.junekim0007.cryptobench.document.DocumentFields.optionalSection
import io.github.junekim0007.cryptobench.document.DocumentFields.optionalSections
import io.github.junekim0007.cryptobench.document.DocumentFields.section
import io.github.junekim0007.cryptobench.document.DocumentFields.string
import io.github.junekim0007.cryptobench.settings.RunKeys

object GlobalDocument : DocumentHandler<GlobalConfig> {

    override val schemaVersion: Int = 1

    private const val SELECTION = "selection"
    private const val RUN = "run"
    private const val POLICY = "policy"
    private const val ANALYSIS = "analysis"
    private const val PROVIDERS = "providers"
    private const val DEVICE_STATE = "deviceState"
    private const val TEST_SET = "testSet"
    private const val EXCLUDE = "exclude"
    private const val KNOWN_VECTORS = "knownVectors"

    private val SECTIONS: List<String> = listOf(SELECTION, RUN, POLICY, ANALYSIS, PROVIDERS, DEVICE_STATE)

    override fun of(value: GlobalConfig): Map<String, Any> = linkedMapOf(
        SELECTION to linkedMapOf<String, Any>(TEST_SET to value.selection.testSet, EXCLUDE to value.selection.exclude.map { RuleDocument.of(it) }).apply { value.selection.knownVectors?.let { put(KNOWN_VECTORS, it) } },
        RUN to RunDocument.of(value.run),
        POLICY to PolicyDocument.of(value.policy),
        ANALYSIS to AnalysisDocument.of(value.analysis),
    ).apply {
        if (value.providers.bundled.isNotEmpty()) put(PROVIDERS, ProvidersDocument.of(value.providers))
        if (value.deviceState.checks.isNotEmpty()) put(DEVICE_STATE, DeviceState.of(value.deviceState))
    }

    override fun parse(document: Map<String, Any>): GlobalConfig {
        val unknown = document.keys.filter { it != SchemaVersion.FIELD && it !in SECTIONS }
        require(unknown.isEmpty()) { "unknown_section: $unknown, known $SECTIONS" }
        return GlobalConfig(
            selection = selection(section(document, SELECTION)),
            run = RunDocument.parse(optionalSection(document, RUN).orEmpty(), RUN, RunKeys.ALL + RunDocument.PASS_ORDER, MeasurePass.Companion::ordered),
            policy = optionalSection(document, POLICY)?.let { PolicyDocument.parse(it, POLICY) } ?: Policy(),
            analysis = optionalSection(document, ANALYSIS)?.let { AnalysisDocument.parse(it, ANALYSIS) } ?: AnalysisSettings(),
            providers = optionalSection(document, PROVIDERS)?.let { ProvidersDocument.parse(it, PROVIDERS) } ?: ProviderSources(),
            deviceState = optionalSection(document, DEVICE_STATE)?.let { DeviceState.parse(it, DEVICE_STATE) } ?: DeviceState(),
            notices = optionalSection(document, RUN)?.let { RunDocument.notices(it, RUN) }.orEmpty(),
        )
    }

    private fun selection(document: Map<String, Any>): Selection {
        expectKeys(document, listOf(TEST_SET, EXCLUDE, KNOWN_VECTORS), SELECTION)
        return Selection(string(document, TEST_SET), RuleDocument.parseList(optionalSections(document, EXCLUDE), "$SELECTION.$EXCLUDE"),
            document[KNOWN_VECTORS]?.toString())
    }
}
