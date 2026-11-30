import io.github.junekim0007.cryptobench.discovery.Discovery
import io.github.junekim0007.cryptobench.discovery.Reprobe
import io.github.junekim0007.cryptobench.discovery.ReusedRun
import io.github.junekim0007.cryptobench.discovery.write.ProbeDirectory
import io.github.junekim0007.cryptobench.files.FileNames
import java.io.File
import java.security.Security

fun main(arguments: Array<String>) = command(arguments,
    "probe <discovery output directory> [<${FileNames.GLOBAL}>] [--reuse]",
    { it.any { argument -> !argument.startsWith("--") } }) {
    val paths = arguments.filterNot { it.startsWith("--") }
    run(File(paths[0]), paths.getOrNull(1)?.let { File(it) }, "--reuse" in arguments)
}

// probe (or reuse) and trial in this JVM, with the global's bundled providers installed; ConfigureKt --host configures from the files.
private fun run(discoveryDirectory: File, globalFile: File?, reuse: Boolean) {
    val discovery = Discovery(ProbeDirectory(discoveryDirectory))
    val installed = globalFile?.let(HostBundled::fromGlobal) ?: HostBundled.Installed(emptyList(), emptyList())
    val reused = if (reuse) reused(discovery) else null
    val captureFile: File
    val trialFile: File
    val requirementsFile: File
    if (reused != null) {
        captureFile = reused.captureFile
        trialFile = reused.trialFile
        requirementsFile = reused.requirementsFile
        System.err.println("notice: probe_reused: ${reused.captureFile.name}")
    } else {
        val probe = discovery.probe(Security.getProviders(), bundled = installed.providers)
        captureFile = probe.captureFile
        val files = discovery.trial(probe.capture, Security.getProviders())
        trialFile = files.trialFile
        requirementsFile = files.requirementsFile
    }
    println(captureFile)
    println(trialFile)
    println(requirementsFile)
}

private fun reused(discovery: Discovery): ReusedRun? = when (val found = discovery.reusable()) {
    is ReusedRun -> found
    is Reprobe -> {
        System.err.println("warning: reuse_refused: ${found.reason}")
        null
    }
}
