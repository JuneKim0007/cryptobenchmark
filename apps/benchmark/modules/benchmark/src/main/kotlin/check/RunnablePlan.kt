package io.github.junekim0007.cryptobench.benchmark.check

import io.github.junekim0007.cryptobench.benchmark.RefusedPlanException
import io.github.junekim0007.cryptobench.preparation.Preparation
import io.github.junekim0007.cryptobench.settings.OnFailure
import io.github.junekim0007.cryptobench.preparation.measurement.BenchmarkCase
import io.github.junekim0007.cryptobench.preparation.prepare.Listing
import io.github.junekim0007.cryptobench.preparation.prepare.PreparationException
import io.github.junekim0007.cryptobench.preparation.prepare.PreparedCase
import io.github.junekim0007.cryptobench.records.StoppedOnFailureException
import io.github.junekim0007.cryptobench.preparation.record.PreparedFile
import io.github.junekim0007.cryptobench.records.Skip
import io.github.junekim0007.cryptobench.preparation.report.SkipFile
import io.github.junekim0007.cryptobench.preparation.shared.FailureText
import java.io.File

/**
 * The orchestrator's side of a run: the listed cases the plan check lets through, each prepared on its own, and the one writer of
 * skipped.yaml and prepared.yaml. A case that fails at any stage is logged and skipped here; nothing else on the benchmark path catches.
 */
class RunnablePlan(
    private val preparation: Preparation,
    private val planCheck: PlanCheck,
    directory: File,
    private val log: (Skip) -> Unit = { System.err.println("skipped: $it") },
) {

    private val skipFile = SkipFile(directory)
    private val preparedFile = PreparedFile(directory)
    private val added = mutableListOf<Skip>()
    private lateinit var listing: Listing

    val skipped: List<Skip> get() = listing.skipped + refused + added

    private var refused: List<Skip> = emptyList()

    private var exhausted: OutOfMemoryError? = null

    // the ids the plan check let through, in listing order
    var listed: List<String> = emptyList()
        private set

    // written: false in a process given its cases by name, which adds to the files the listing wrote instead of replacing them.
    fun list(effective: File, written: Boolean): List<BenchmarkCase> {
        listing = preparation.list(effective)
        val checked = try {
            planCheck.runnable(listing.cases, listing.global.processRepetitions)
        } catch (refused: RefusedPlanException) {
            // every case refused: the refusals are this run's skips, so the host reads them as it reads any other
            if (written && refused.skipped.isNotEmpty()) {
                skipFile.write(listing.skipped + refused.skipped)
                preparedFile.listed(listing, emptyList())
            }
            throw refused
        }
        refused = checked.skipped
        listed = checked.runnable.map { it.id }
        if (written) {
            skipFile.write(skipped)
            preparedFile.listed(listing, checked.runnable)
        }
        return checked.runnable
    }

    // A device process lists afresh only onto a cleared plan; given its cases by name, or beside a plan already there (the dry pass after
    // its process's timed cases), it adds to that plan.
    fun listedOnDevice(effective: File, named: Boolean): List<BenchmarkCase> = list(effective, written = !named && !preparedFile.file.isFile)

    fun prepared(case: BenchmarkCase): PreparedCase? =
        guarded(case, Skip.PREPARATION, PREPARATION_FAILED, onFailure = { preparedFile.failed(case.id) }) {
            preparation.prepareOne(case).also(preparedFile::prepared)
        }

    // Every listed case prepared in turn; the host's one process for all of them.
    fun preparedAll(effective: File): List<PreparedCase> {
        val prepared = list(effective, written = true).mapNotNull(::prepared)
        stopIfSkipped()
        require(prepared.isNotEmpty()) { "nothing_prepared: every case was skipped, see ${skipFile.file}" }
        return prepared
    }

    // Memory exhausted during the check: the failing case is recorded, then every later case stops the run.
    fun <T> guarded(case: BenchmarkCase, stage: String, code: String, onFailure: () -> Unit = {}, block: () -> T): T? {
        exhausted?.let { throw it }
        return try {
            block()
        } catch (failure: Throwable) {
            val reason = (failure as? PreparationException)?.reason ?: FailureText.of(failure, "$code: ")
            onFailure()
            Skip(stage, case.provider, case.type, case.algorithm, reason, case.id).also { skip ->
                added += skip
                skipFile.added(skip)
                log(skip)
            }
            if (failure is OutOfMemoryError && stage == CHECK) exhausted = failure
            null
        }
    }

    // onFailure: stop: a rejected selection or a case preparation could not build stops the run, with every skip so far.
    fun stopIfSkipped() {
        val stopping = listing.skipped + added.filter { it.stage == Skip.PREPARATION }
        if (stopping.isNotEmpty() && listing.global.onFailure == OnFailure.STOP) throw StoppedOnFailureException(stopping)
    }

    companion object {
        const val PREPARATION_FAILED = "preparation_failed"
        const val MEASURE_FAILED = "measure_failed"
        const val CHECK_FAILED = "check_failed"
        const val BENCHMARK = "benchmark"
        const val CHECK = "check"
    }
}
