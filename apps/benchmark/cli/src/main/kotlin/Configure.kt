import io.github.junekim0007.cryptobench.config.Configuration
import io.github.junekim0007.cryptobench.files.FileNames
import java.io.File

// Both routes configure here, file to file; --host adds the notes of the bundled providers this host JVM could not install.
fun main(arguments: Array<String>) = command(arguments,
    "configure <probe_*.yaml> <trial_*.yaml> <configuration output directory> [<${FileNames.GLOBAL}>] [--facts=<facts.yaml>] [--host]",
    { it.count { argument -> !argument.startsWith("--") } >= 3 }) {
    val paths = arguments.filterNot { it.startsWith("--") }
    val captureFile = File(paths[0])
    val trialFile = File(paths[1])
    val configurationDirectory = File(paths[2])
    val globalFile = paths.getOrNull(3)?.let { File(it) }
    val factsFile = arguments.firstOrNull { it.startsWith("--facts=") }?.removePrefix("--facts=")?.let { File(it) }
    for (required in listOf(captureFile, trialFile)) require(required.isFile) { "missing_file: ${required.path}" }
    val configuration = Configuration(configurationDirectory.apply { mkdirs() })
    val inventoryFile = configuration.inventory(captureFile, trialFile)
    println(inventoryFile)
    val notes = if ("--host" in arguments && globalFile != null) HostBundled.fromGlobal(globalFile).notes else emptyList()
    printEffective(configuration, globalFile, inventoryFile, factsFile, notes)
}
