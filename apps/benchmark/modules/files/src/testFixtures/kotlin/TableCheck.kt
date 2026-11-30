package io.github.junekim0007.cryptobench.files

/** One test over a table of rows: every row is checked, and one AssertionError names each failing row, each row's own failure suppressed in it. */
object TableCheck {

    fun <R> all(rows: Iterable<R>, name: (R) -> String = { it.toString() }, check: (R) -> Unit) {
        val table = rows.toList()
        val failed = table.mapNotNull { row ->
            try {
                check(row)
                null
            } catch (e: InterruptedException) {
                throw e
            } catch (e: AssertionError) {
                name(row) to e
            } catch (e: Exception) {
                name(row) to e
            }
        }
        if (failed.isEmpty()) return
        val summary = failed.joinToString("\n") { (row, e) -> "$row: ${e::class.java.simpleName}: ${e.message}" }
        throw AssertionError("${failed.size} of ${table.size} rows failed:\n$summary").apply { failed.forEach { addSuppressed(it.second) } }
    }
}
