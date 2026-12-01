package io.github.junekim0007.cryptobench.config

import io.github.junekim0007.cryptobench.config.inventory.dto.Inventory
import io.github.junekim0007.cryptobench.config.inventory.dto.InventoryEntry
import io.github.junekim0007.cryptobench.config.inventory.dto.InventorySource
import io.github.junekim0007.cryptobench.config.testset.dto.Rule
import io.github.junekim0007.cryptobench.document.YamlCodec
import io.github.junekim0007.cryptobench.document.names.AlgorithmNames
import io.github.junekim0007.cryptobench.document.names.dto.Canonical
import io.github.junekim0007.cryptobench.files.RepositoryFiles
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.security.Security
import javax.crypto.KeyGenerator

class AlgorithmNamesTest {

    private val names = AlgorithmNames.catalog

    @Suppress("UNCHECKED_CAST")
    @Test
    fun theCasesSharedWithPerfRepairResolveAlike() {
        val document = YamlCodec.DOCUMENT.load(File(RepositoryFiles.catalogue, "name-index-cases.yaml").readText())
        val cases = document["cases"] as List<Map<String, Any?>>
        assertTrue(cases.size > 20)
        for (case in cases) {
            val expected = Canonical(case["canonical"] as String, case["keySize"] as Int?, case["known"] as Boolean)
            assertEquals("${case["type"]} ${case["name"]}", expected, names.canonical(case["type"] as String, case["name"] as String))
        }
        for (case in document["keyTypes"] as List<Map<String, Any?>>) {
            assertEquals("${case["name"]}", Canonical(case["canonical"] as String, case["keySize"] as Int?, case["known"] as Boolean), names.keyType(case["name"] as String))
        }
        for (case in document["refusals"] as List<Map<String, Any?>>) {
            val error = assertThrows(IllegalArgumentException::class.java) { AlgorithmNames.parse(YamlCodec.DOCUMENT.load("schemaVersion: 2\n${case["body"]}")) }
            assertTrue("${case["id"]}: ${error.message}", error.message!!.startsWith("${case["code"]}:") && (case["says"] as String?).orEmpty() in error.message!!)
        }
    }

    @Test
    fun noTwoServicesOfOneRunningProviderShareACanonicalName() {
        val clashes = Security.getProviders().flatMap { provider ->
            provider.services.groupBy { it.type to names.key(it.type, it.algorithm) }
                .filterValues { it.size > 1 }
                .map { (key, same) -> "${provider.name}.${key.first} ${same.map { it.algorithm }}" }
        }
        assertEquals(emptyList<String>(), clashes)
    }

    @Suppress("UNCHECKED_CAST")
    @Test
    fun everyCataloguedSpellingResolvesToItsCanonicalName() {
        val text = AlgorithmNames::class.java.getResource(AlgorithmNames.FILE)!!.readText()
        val catalog = YamlCodec.DOCUMENT.load(text)[AlgorithmNames.SPELLINGS] as Map<String, Map<String, List<String>?>>
        for ((type, spellings) in catalog) {
            for ((canonical, aliases) in spellings) {
                for (spelling in listOf(canonical, canonical.lowercase()) + aliases.orEmpty()) {
                    assertEquals("$type $spelling", Canonical(canonical), names.canonical(type, spelling))
                }
            }
        }
    }

    // one fold per language agrees with ignore-case equality only on ASCII
    @Test
    fun everySpellingOfTheNamesFileIsAscii() {
        fun words(value: Any?): List<String> = when (value) {
            is Map<*, *> -> value.entries.flatMap { words(it.key) + words(it.value) }
            is List<*> -> value.flatMap(::words)
            else -> listOf(value.toString())
        }
        val text = AlgorithmNames::class.java.getResource(AlgorithmNames.FILE)!!.readText()
        assertEquals(emptyList<String>(), words(YamlCodec.DOCUMENT.load(text)).filter { word -> word.any { it.code > 127 } })
    }

    // read() names the file after the code; the shared refusals go through parse()
    @Test
    fun aSchemaOneNamesFileOrOneWithoutSpellingsIsReadRefusedNamingTheFile() {
        for ((text, message) in listOf(
            "schemaVersion: 1\nnames:\n  MessageDigest:\n    SHA-256: [SHA256]\n" to "unsupported_schema_version: name-index.yaml: 1, this build reads 2",
            "schemaVersion: 2\nsized: {}\n" to "names_schema: name-index.yaml: no spellings: section",
        )) {
            assertEquals(message, assertThrows(IllegalArgumentException::class.java) { AlgorithmNames.read(text) }.message)
        }
    }

    @Test
    fun everySecretKeyARunningKeyGeneratorMakesNamesAKeyType() {
        val unnamed = Security.getProviders().flatMap { p -> p.services.filter { it.type == "KeyGenerator" }.map { p to it.algorithm } }
            .mapNotNull { (p, algorithm) -> runCatching { KeyGenerator.getInstance(algorithm, p).generateKey().algorithm }.getOrNull()?.let { "${p.name} $algorithm" to it } }
            .filter { (_, key) -> !names.keyType(key).known }
        assertEquals(emptyList<Pair<String, String>>(), unnamed)
    }

    @Test
    fun anInventoryRefusesTwoSpellingsOfOneNameButKeepsKeySizesApart() {
        val source = InventorySource("capture.yaml", "trial.yaml", emptyMap())
        fun inventory(vararg names: String) = Inventory(source, mapOf("P" to mapOf("MessageDigest" to names.associateWith { InventoryEntry(runs = true) })))
        val error = assertThrows(IllegalArgumentException::class.java) { inventory("SHA-1", "SHA") }
        assertTrue(error.message!!, error.message!!.startsWith("duplicate_name: P.MessageDigest"))
        Inventory(source, mapOf("P" to mapOf("Cipher" to listOf("AES/GCM/NoPadding", "AES_128/GCM/NoPadding").associateWith { InventoryEntry(runs = true) })))
    }

    @Test
    fun aRuleMatchesEverySpellingOfItsName() {
        assertTrue(Rule(type = "MessageDigest", name = "SHA256").matches(AlgorithmNames.catalog, "SUN", "MessageDigest", "SHA-256"))
        assertTrue(Rule(name = "aes/cbc/pkcs7padding").matches(AlgorithmNames.catalog, "P", "Cipher", "AES/CBC/PKCS5PADDING"))
        assertFalse(Rule(name = "SHA256").matches(AlgorithmNames.catalog, "P", "MessageDigest", "SHA-512"))
    }

    @Test
    fun patternsMatchTheGivenOrTheCanonicalSpelling() {
        assertTrue(names.matches("MessageDigest", "sha", "SHA-1"))
        assertTrue(names.matches("MessageDigest", "SHA-*", "SHA256"))
        assertTrue(names.matches("Cipher", "*/GCM/*", "AES_128/GCM/NoPadding"))
        assertFalse(names.matches("Cipher", "AES/GCM/NoPadding", "AES_128/GCM/NoPadding"))
    }
}
