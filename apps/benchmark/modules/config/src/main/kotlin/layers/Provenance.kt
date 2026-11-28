package io.github.junekim0007.cryptobench.config.layers

/** generatedFrom.settings: each value written, to the layer that set it or "default"; what the layers set that is not written stays listed. */
object Provenance {

    const val DEFAULT = "default"

    /** inherited: a written block to the block its unset leaves came from, labelled with that leaf's source "via" it; omitted: a block the layers
     *  set that does not run, to the key that left it out, labelled on each of its unwritten leaves. */
    fun settings(written: Map<String, Any>, stack: LayerStack.Merged, inherited: Map<String, String> = emptyMap(),
                 omitted: Map<String, String> = emptyMap()): Map<String, String> {
        val settings = LinkedHashMap<String, String>()
        for (path in leaves(written, "")) {
            settings[path] = source(path, stack) ?: inherited.entries.firstOrNull { path.startsWith("${it.key}.") }
                ?.let { (block, from) -> source(from + path.removePrefix(block), stack)?.let { "$it via $from" } } ?: DEFAULT
        }
        stack.sources.filterKeys { source -> settings.keys.none { it == source || it.startsWith("$source.") || source.startsWith("$it.") } }
            .forEach { (source, index) ->
                val left = omitted.entries.firstOrNull { source == it.key || source.startsWith("${it.key}.") }
                settings[source] = stack.named(index) + (left?.let { " (not run: ${it.value})" } ?: "")
            }
        return settings
    }

    /** The message of a failed parse with the layer that wrote the key it names: the longest source at or above a named path, else below it. */
    fun located(message: String, stack: LayerStack.Merged): String {
        val named = message.substringBefore(", known")
        val paths = DOTTED.findAll(named).map { it.value }.toList() +
            LISTED.findAll(named).toList().flatMap { found ->
                found.groupValues[2].split(", ").flatMap { listOfNotNull(it, found.groupValues[1].ifEmpty { null }?.let { block -> "$block.$it" }) }
            }
        val sources = stack.sources.entries.sortedByDescending { it.key.length }
        val source = sources.firstOrNull { (written, _) -> paths.any { it == written || it.startsWith("$written.") } }
            ?: sources.firstOrNull { (written, _) -> paths.any { written.startsWith("$it.") } }
        return source?.let { "$message (${stack.named(it.value)})" } ?: message
    }

    private fun source(path: String, stack: LayerStack.Merged): String? =
        stack.sources.entries.firstOrNull { (source, _) -> path == source || path.startsWith("$source.") || source.startsWith("$path.") }?.let { stack.named(it.value) }

    private val DOTTED = Regex("""[A-Za-z_]\w*(\.[A-Za-z_]\w*)+""")

    // a key list, after the block that holds it when the message names one: `run [sed]`, `[selection]`
    private val LISTED = Regex("""(?:([A-Za-z_][\w.]*) )?\[([^\]]*)]""")

    private fun leaves(value: Any?, prefix: String): List<String> =
        if (value is Map<*, *> && value.isNotEmpty()) value.entries.flatMap { (key, inner) -> leaves(inner, if (prefix.isEmpty()) "$key" else "$prefix.$key") }
        else listOf(prefix)
}
