package io.github.junekim0007.cryptobench.files

/** One test over a table of rows: every row is checked, and one AssertionError names each failing row, not only the first. */
object TableCheck {

    fun <R> all(rows: Iterable<R>, name: (R) -> String = { it.toString() }, check: (R) -> Unit) {
        val failed = rows.mapNotNull { row ->
            try {
                check(row)
                null
            } catch (e: AssertionError) {
                "${name(row)}: ${e.message}"
            } catch (e: Exception) {
                "${name(row)}: ${e::class.java.simpleName}: ${e.message}"
            }
        }
        if (failed.isNotEmpty()) throw AssertionError("${failed.size} of ${rows.count()} rows failed:\n" + failed.joinToString("\n"))
    }
}
