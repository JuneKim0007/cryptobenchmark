package io.github.junekim0007.cryptobench.config

import io.github.junekim0007.cryptobench.config.global.GlobalDocument
import io.github.junekim0007.cryptobench.config.global.RunDocument
import io.github.junekim0007.cryptobench.document.YamlCodec
import io.github.junekim0007.cryptobench.settings.RunKeys
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** run.passOrder: which of the defined passes run and in what order, its refusals, its provenance, and that effective.yaml never holds it. */
class PassOrderTest {

    @get:Rule
    val folder = TemporaryFolder()

    private val codec = DocumentFixture().codec

    private val example = listOf(File("example"), File("../modules/config/example")).first { File(it, "config_global_example.yaml").isFile }

    private val three = "metrics: [TIME, ALLOCATION], passes: {timing: {samples: 5}, energy: {samples: 6}, allocation: {samples: 7}}"

    private fun run(text: String) = GlobalDocument.parse(codec.load(Fixtures.seeded("schemaVersion: 1\nselection: {testSet: t.yaml}\n$text"))).run

    private fun names(text: String) = run(text).passes.map { it.name }

    private fun file(name: String, text: String): File = File(folder.root, name).apply { parentFile.mkdirs(); writeText(text) }

    private fun refused(composition: File): String = assertThrows(IllegalArgumentException::class.java) { AuthoredFiles().read(composition) }.message!!

    @Suppress("UNCHECKED_CAST")
    private fun effective(composition: File, out: String): Map<String, Any> {
        listOf("config_capture_example.yaml", "config_trial_example.yaml").forEach { File(example, it).copyTo(File(folder.root, it), overwrite = true) }
        if (!File(folder.root, "t.yaml").isFile) file("t.yaml", "schemaVersion: 1\n")
        val configuration = Configuration(folder.newFolder(out)).apply { inventory(File(folder.root, "config_capture_example.yaml"), File(folder.root, "config_trial_example.yaml")) }
        return YamlCodec.DOCUMENT.load(configuration.effective(composition, notes = emptyList()).readText())
    }

    @Suppress("UNCHECKED_CAST")
    private fun settings(effective: Map<String, Any>) = (effective["generatedFrom"] as Map<String, Any>)["settings"] as Map<String, String>

    @Test
    fun withoutPassOrderEveryDefinedPassRunsInItsOrder() {
        assertEquals(listOf("timing", "energy", "allocation"), names("run: {$three}\n"))
    }

    @Test
    fun passOrderRunsTheNamedPassesInItsOrder() {
        assertEquals(listOf("energy"), names("run: {$three, passOrder: [energy]}\n"))
        assertEquals(listOf("timing", "allocation", "energy"), names("run: {$three, passOrder: [timing, allocation, energy]}\n"))
    }

    @Test
    fun aBadPassOrderIsRefusedByItsCode() {
        listOf(
            "run: {$three, passOrder: []}\n" to "invalid: run.passOrder [], expected one or more of the defined passes [timing, energy, allocation]",
            "run: {$three, passOrder: [timing, timing]}\n" to "duplicate: run.passOrder [timing, timing]",
            "run: {$three, passOrder: [timing, memory]}\n" to "invalid: run.passOrder memory, defined [timing, energy, allocation]",
            "run: {passes: {timing: {samples: 5}}, passOrder: [timing, energy]}\n" to "invalid: run.passOrder energy, defined [timing]",
            "run: {passOrder: [timing]}\n" to "invalid: run.passOrder timing, defined []",
            "run: {$three, passOrder: energy}\n" to "wrong_type: run.passOrder, expected a list of pass names",
            "run: {$three, passOrder: [1]}\n" to "wrong_type: run.passOrder, expected a list of pass names",
            "run: {$three, passOrder: ~}\n" to "wrong_type: run.passOrder, expected a list of pass names; null deletes nothing",
            "run: {$three, passOrder: [energy, allocation]}\n" to "missing_pass: run.passes [energy, allocation]",
            "run: {passes: {timing: {samples: 5}, energy: {}}, passOrder: [timing]}\n" to "missing_field: run.passes.energy.samples",
        ).forEach { (text, code) ->
            val message = assertThrows(text, IllegalArgumentException::class.java) { run(text) }.message!!
            assertTrue("$text: $message", message.startsWith(code))
        }
    }

    @Test
    fun theRunningSetAloneMeetsTheRulesAcrossPasses() {
        assertEquals(listOf("timing"), names("run: {passes: {timing: {samples: 5}, allocation: {samples: 5}}, passOrder: [timing]}\n"))
    }

    @Test
    fun effectiveYamlWritesThePassesThatRunAndNeverPassOrder() {
        val chosen = run("run: {$three, passOrder: [timing, allocation]}\n")
        val written = RunDocument.of(chosen)
        assertFalse(RunDocument.PASS_ORDER in written)
        @Suppress("UNCHECKED_CAST")
        assertEquals(listOf("timing", "allocation"), (written["passes"] as Map<String, Any>).keys.toList())
        val refused = assertThrows(IllegalArgumentException::class.java) {
            RunDocument.parse(written + (RunDocument.PASS_ORDER to listOf("timing")), "run", RunKeys.ALL) { defined, _, _ -> defined }
        }.message!!
        assertTrue(refused, refused.startsWith("unknown_keys: run [passOrder], known ["))
    }

    @Test
    fun anOverlayWithOnlyPassOrderSelectsFromTheBasePasses() {
        file("base.yaml", "schemaVersion: 1\nselection: {testSet: t.yaml}\nrun: {orderSeed: 1, passes: {timing: {samples: 5}, energy: {samples: 9}}}\n")
        file("energy.yaml", "run: {passOrder: [energy]}\n")
        file("t.yaml", "schemaVersion: 1\n")
        val authored = AuthoredFiles().read(file("c.yaml", "schemaVersion: 1\nlayers: [base.yaml, energy.yaml]\n"))
        assertEquals(listOf("energy" to 9), authored.global.run.passes.map { it.name to it.samples })
    }

    @Test
    fun aPassAnOverlayAddsBeyondTheBasePassOrderDoesNotRunAndIsLabelled() {
        file("base.yaml", "schemaVersion: 1\nselection: {testSet: t.yaml}\nrun: {orderSeed: 1, passes: {timing: {samples: 5}}, passOrder: [timing]}\n")
        file("allocation.yaml", "run: {passes: {allocation: {samples: 2}}}\n")
        val written = effective(file("c.yaml", "schemaVersion: 1\nlayers: [base.yaml, allocation.yaml]\n"), "out")
        @Suppress("UNCHECKED_CAST")
        assertEquals(listOf("timing"), ((written["run"] as Map<String, Any>)["passes"] as Map<String, Any>).keys.toList())
        assertEquals(listOf("layer 2 allocation.yaml (not run: run.passOrder)", "layer 1 base.yaml"),
            listOf(settings(written)["run.passes.allocation.samples"], settings(written)["run.passOrder"]))
    }

    @Test
    fun aPassOrderRefusalAndAnUnknownPassNameTheLayerThatWroteThem() {
        file("base.yaml", "schemaVersion: 1\nselection: {testSet: t.yaml}\nrun: {orderSeed: 1, passes: {timing: {samples: 5}, energy: {samples: 9}}, passOrder: [timing]}\n")
        file("null.yaml", "run: {passOrder: ~}\n")
        file("unknown.yaml", "run: {passOrder: [memory]}\n")
        file("memory.yaml", "run: {passes: {memory: {samples: 1}}}\n")
        mapOf(
            "null.yaml" to "wrong_type: a.yaml: run.passOrder, expected a list of pass names; null deletes nothing (layer 2 null.yaml)",
            "unknown.yaml" to "invalid: a.yaml: run.passOrder memory, defined [timing, energy] (layer 2 unknown.yaml)",
            "memory.yaml" to "invalid: a.yaml: run.passes.memory, known [timing, energy, allocation] (layer 2 memory.yaml)",
        ).forEach { (overlay, message) -> assertEquals(message, refused(file("a.yaml", "schemaVersion: 1\nlayers: [base.yaml, $overlay]\n"))) }
    }

    @Test
    fun anEnergyOverlayWritesWhatTheFlatEnergyFileWritesApartFromGeneratedFrom() {
        file("base.yaml", "schemaVersion: 1\nselection: {testSet: t.yaml}\n" +
            "run: {orderSeed: 1, passes: {timing: {samples: 50}, energy: {samples: 100, minWindowSeconds: 6, caseCooldownSeconds: 4}}}\n")
        file("energy.yaml", "run: {passes: {energy: {samples: 20}}, passOrder: [energy]}\n")
        val composed = effective(file("c.yaml", "schemaVersion: 1\nlayers: [base.yaml, energy.yaml]\n"), "composed")
        val flat = effective(file("flat.yaml", "schemaVersion: 1\nselection: {testSet: t.yaml}\n" +
            "run: {orderSeed: 1, passes: {energy: {samples: 20, minWindowSeconds: 6, caseCooldownSeconds: 4}}}\n"), "flat")
        assertEquals(flat - "generatedFrom", composed - "generatedFrom")
        assertEquals("layer 1 base.yaml (not run: run.passOrder)", settings(composed)["run.passes.timing.samples"])
    }
}
