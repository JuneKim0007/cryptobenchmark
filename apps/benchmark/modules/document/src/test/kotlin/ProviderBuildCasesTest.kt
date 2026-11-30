package io.github.junekim0007.cryptobench.document

import io.github.junekim0007.cryptobench.document.YamlCodec
import io.github.junekim0007.cryptobench.document.catalogue.CatalogueOverlays
import io.github.junekim0007.cryptobench.files.RepositoryFiles
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

/** CatalogueOverlays.build over tests/contracts/catalogue/provider-build-cases.yaml, the cases lib provider_builds.nearest reads too. */
class ProviderBuildCasesTest {

    @Test
    @Suppress("UNCHECKED_CAST")
    fun eachCaseTakesTheBuildPythonTakes() {
        val file = File(RepositoryFiles.catalogue, "provider-build-cases.yaml")
        val document = YamlCodec.DOCUMENT.load(file.readText())
        val keys = document["builds"] as List<String>
        val overlays = CatalogueOverlays(keys.associateWith { it.substringBefore(" @ ") }, emptyList(), emptyList())
        for (case in document["cases"] as List<Map<String, Any?>>) {
            assertEquals(case["id"].toString(), case["build"], overlays.build(case["provider"] as String, case["platform"] as String?))
        }
    }
}
