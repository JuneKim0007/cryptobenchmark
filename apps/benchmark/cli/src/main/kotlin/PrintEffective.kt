import io.github.junekim0007.cryptobench.config.Configuration
import io.github.junekim0007.cryptobench.files.FileNames
import java.io.File

// Configure's and Probe's tail once the inventory is printed: effective.yaml, then its warnings and skips on stderr.
internal fun printEffective(configuration: Configuration, globalFile: File?, inventoryFile: File, factsFile: File?, notes: List<String>) {
    if (globalFile == null) {
        System.err.println("warning: no ${FileNames.GLOBAL} given; ${FileNames.EFFECTIVE} not written")
        return
    }
    val effectiveFile = configuration.effective(globalFile, inventoryFile, factsFile, notes)
    println(effectiveFile)
    val effective = configuration.readEffective(effectiveFile)
    effective.warnings.forEach { System.err.println("warning: $it") }
    effective.skipped.forEach { System.err.println("skipped: $it") }
}
