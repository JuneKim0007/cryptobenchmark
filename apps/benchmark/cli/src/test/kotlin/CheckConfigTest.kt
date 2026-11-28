import io.github.junekim0007.cryptobench.config.layers.LayerStack
import io.github.junekim0007.cryptobench.document.YamlCodec
import io.github.junekim0007.cryptobench.files.RepositoryFiles
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.yaml.snakeyaml.LoaderOptions
import org.yaml.snakeyaml.Yaml
import org.yaml.snakeyaml.constructor.SafeConstructor
import java.io.File
import java.util.concurrent.TimeUnit

/** CheckConfigKt's resolved document is what the layers merge to, schemaVersion first, and a flat file's is the file as read. */
class CheckConfigTest {

    @get:Rule
    val folder = TemporaryFolder()

    @Suppress("UNCHECKED_CAST")
    private fun checked(file: File): Map<String, Any> {
        val java = File(System.getProperty("java.home"), "bin/java").path
        val process = ProcessBuilder(java, "-cp", System.getProperty("java.class.path"), "CheckConfigKt", file.path).directory(folder.root).start()
        process.outputStream.close()
        val stdout = process.inputStream.bufferedReader().readText()
        process.errorStream.readBytes()
        check(process.waitFor(120, TimeUnit.SECONDS) && process.exitValue() == 0) { "CheckConfigKt failed: $stdout" }
        return (Yaml(SafeConstructor(LoaderOptions())).load<List<Any>>(stdout).single() as Map<String, Any>)
    }

    private fun file(name: String, text: String): File = File(folder.root, name).apply { parentFile.mkdirs(); writeText(text) }

    @Test
    fun aCompositionResolvesToItsMergedLayersWithSchemaVersionFirst() {
        file("t.yaml", "schemaVersion: 1\n")
        file("base.yaml", "schemaVersion: 1\nselection: {testSet: t.yaml}\nrun: {orderSeed: 1, passes: {timing: {samples: 5}, energy: {samples: 9}}}\n")
        file("overlays/energy.yaml", "run: {passes: {energy: {samples: 2}}, passOrder: [energy]}\n")
        val composition = file("energy.yaml", "schemaVersion: 1\nlayers: [base.yaml, overlays/energy.yaml]\n")
        val checked = checked(composition)
        val stack = LayerStack.read(composition)
        assertEquals(mapOf("schemaVersion" to 1) + stack.document, checked["resolved"])
        assertEquals(listOf("schemaVersion", "selection", "run"), (checked["resolved"] as Map<*, *>).keys.toList())
        assertEquals(stack.layers.map { mapOf("path" to it.path, "sha256" to it.sha256) }, checked["sources"])
    }

    /** The example is read by Python too (tests/contracts/documents/config_global_example.json), so resolved equals both languages' read. */
    @Test
    fun aFlatFileResolvesToTheFileAsRead() {
        val example = RepositoryFiles.example("config", "config_global_example.yaml")
        listOf(example.name, "config_testset_example.yaml").forEach { RepositoryFiles.example("config", it).copyTo(File(folder.root, it)) }
        val checked = checked(File(folder.root, example.name))
        assertEquals(YamlCodec.DOCUMENT.load(example.readText()), checked["resolved"])
        assertEquals(listOf(example.name), (checked["sources"] as List<*>).map { (it as Map<*, *>)["path"] })
    }
}
