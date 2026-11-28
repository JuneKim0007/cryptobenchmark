import io.github.junekim0007.cryptobench.config.AuthoredFiles
import io.github.junekim0007.cryptobench.config.global.GlobalDocument
import io.github.junekim0007.cryptobench.contract.bundled.BundledProvider
import io.github.junekim0007.cryptobench.document.SchemaVersion
import io.github.junekim0007.cryptobench.document.YamlCodec
import io.github.junekim0007.cryptobench.files.FileNames
import java.io.File

// The parse-only check before any build: the real parsers, no capture, nothing written; one YAML document on stdout.
// resolved: the merged document the parser read; sources: each layer as listed, lowest first, the composition last.
fun main(arguments: Array<String>) = command(arguments, "checkconfig <${FileNames.GLOBAL}>...", { it.isNotEmpty() }) {
    val checked = arguments.map { path ->
        val authored = AuthoredFiles().read(File(path))
        linkedMapOf("global" to path, "testSet" to authored.testSetFile.path,
                    "bundled" to authored.global.providers.bundled.map(BundledProvider::entry),
                    "resolved" to linkedMapOf<String, Any>(SchemaVersion.FIELD to GlobalDocument.schemaVersion).apply { putAll(authored.stack.document) },
                    "sources" to authored.stack.layers.map { linkedMapOf("path" to it.path, "sha256" to it.sha256) })
    }
    print(YamlCodec.DOCUMENT.dump(checked))
}
