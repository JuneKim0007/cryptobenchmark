import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    kotlin("jvm") version "2.2.21" apply false
}

val moduleDirectories = mapOf(
    "files" to "../../apps/benchmark/modules/files",
    "jca" to "../../apps/benchmark/modules/jca",
    "document" to "../../apps/benchmark/modules/document",
    "contract" to "../../apps/benchmark/modules/environment/contract",
    "discovery" to "../../apps/benchmark/modules/environment/discovery",
    "config" to "../../apps/benchmark/modules/config",
    "preparation" to "../../apps/benchmark/modules/preparation",
    "benchmark" to "../../apps/benchmark/modules/benchmark",
)

val snakeyaml = libs.snakeyaml

configure(subprojects.filter { it.name in moduleDirectories }) {
    apply(plugin = "org.jetbrains.kotlin.jvm")

    repositories { mavenCentral() }

    extensions.configure<JavaPluginExtension> {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    val moduleDirectory = rootDir.resolve(moduleDirectories.getValue(name))

    extensions.configure<org.jetbrains.kotlin.gradle.dsl.KotlinJvmProjectExtension> {
        compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
        val leaf = name in listOf("files", "jca", "document")
        val sources = listOfNotNull(
            File(moduleDirectory, "src/main/kotlin"),
            rootDir.resolve(moduleDirectories.getValue("files")).resolve("src/main/kotlin").takeIf { !leaf && name != "contract" },
            rootDir.resolve(moduleDirectories.getValue("jca")).resolve("src/main/kotlin").takeIf { !leaf && name != "contract" },
            rootDir.resolve(moduleDirectories.getValue("document")).resolve("src/main/kotlin").takeIf { !leaf },
            rootDir.resolve(moduleDirectories.getValue("contract")).resolve("src/main/kotlin").takeIf { name in listOf("discovery", "config", "preparation", "benchmark") },
            rootDir.resolve("../../apps/benchmark/modules/settings/src/main/kotlin").takeIf { !leaf && name !in listOf("contract", "discovery") },
            rootDir.resolve("../../apps/benchmark/modules/records/src/main/kotlin").takeIf { !leaf && name !in listOf("contract", "discovery") },
            rootDir.resolve("../../apps/benchmark/modules/catalogue/src/main/kotlin").takeIf { !leaf && name !in listOf("contract", "discovery") },
            rootDir.resolve(moduleDirectories.getValue("preparation")).resolve("src/main/kotlin").takeIf { name == "benchmark" },
        )
        sourceSets["main"].kotlin.setSrcDirs(sources)
        val filesDirectory = rootDir.resolve(moduleDirectories.getValue("files"))
        val fixtures = name !in listOf("files", "jca", "contract")
        sourceSets["test"].kotlin.setSrcDirs(listOfNotNull(
            File(moduleDirectory, "src/test/kotlin"),
            filesDirectory.resolve("src/testFixtures/kotlin").takeIf { fixtures },
            filesDirectory.resolve("src/main/kotlin").takeIf { fixtures && leaf },
        ))
    }

    val resourceDirectories = listOf(File(moduleDirectory, "src/main/resources"))
    if (name in listOf("document", "config", "preparation", "benchmark", "discovery")) apply(from = rootDir.resolve("../../apps/benchmark/gradle/guide-resources.gradle"))
    extensions.configure<SourceSetContainer> {
        named("main") { resources.setSrcDirs(resourceDirectories) }
        named("test") { resources.setSrcDirs(listOf(File(moduleDirectory, "src/test/resources"))) }
    }

    dependencies {
        "implementation"(snakeyaml)
        "testImplementation"("junit:junit:4.13.2")
    }

    tasks.withType<Test>().configureEach {
        workingDir = moduleDirectory
        systemProperty("capture.dir", layout.buildDirectory.dir("capture").get().asFile.path)
        System.getProperty("examples.update")?.let { systemProperty("examples.update", it) }
        testLogging { showStandardStreams = true }
    }
}
