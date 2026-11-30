import io.github.junekim0007.cryptobench.config.Configuration
import io.github.junekim0007.cryptobench.files.FileNames
import java.io.File

// Configure's tail once the inventory is printed: effective.yaml; its warnings and skips are in report.yaml, which the runner logs.
internal fun printEffective(configuration: Configuration, globalFile: File?, inventoryFile: File, factsFile: File?, notes: List<String>) {
    if (globalFile == null) {
        System.err.println("warning: no ${FileNames.GLOBAL} given; ${FileNames.EFFECTIVE} not written")
        return
    }
    println(configuration.effective(globalFile, inventoryFile, factsFile, notes))
}
