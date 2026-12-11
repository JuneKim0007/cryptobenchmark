"""The one rules table a result is held against (decision 24): each row a code, its scope, severity and check. Findings are data; the launch
loop, the block end, the restart and the audit each decide what to do with them."""
import dataclasses, functools, pathlib, re, statistics

from cryptobench.shared import paths
from cryptobench.shared.device.clocks import described
from cryptobench.shared.document.document import read_json, read_yaml
from cryptobench.shared.errors.input_error import InputError
from cryptobench.stages.measurement.session.blocks import run_files
from cryptobench.stages.measurement.session.failed import CASE_FAILED, CLOCK_CAPPED, SKIPPED, TEMPERATURE_DISCARDED
from cryptobench.stages.measurement.validation.rejected import run_of

FAIL, NOTE = "fail", "note"
# PASS: a run row of the pass sized by its window (min_window, the energy pass) only
CASE, RUN, PASS = "case", "run", "pass"
# androidx targets about 100 ms a sample; collapsed samples seen on a device were under 0.1 ms
SHORT_SAMPLE_MS = 1.0
# androidx ends a warm-up at 8 s whether or not the timing has settled; it does not report which happened
WARMUP_NEAR_CAP_S = 6.0
# androidx prefixes a result with the error ids it suppressed: EMULATOR_measure[...], DEBUGGABLE_EMULATOR_measure[...]
SUPPRESSED_PREFIX = re.compile(r"^(?:[A-Z][A-Z0-9-]*_)+(?=measure\[)")


@dataclasses.dataclass(frozen=True)
class Finding:
    code: str
    scope: str
    run: str | None
    case: str | None
    detail: str
    severity: str

    def document(self):
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class Result:
    """One attempt's pulled benchmarkData: run names its process folder, samples the count the launch asked for (None: the pass's)."""
    run: str
    case: str
    path: pathlib.Path
    samples: int | None = None

    @functools.cached_property
    def benchmarks(self):
        """Every benchmark of the file, or why there is none."""
        try:
            found = read_json(self.path).get("benchmarks") or []
            return found if found else "no benchmark"
        except (OSError, ValueError, AttributeError) as error:
            return f"nothing readable ({type(error).__name__})"


def _sample_ms(benchmark):
    return benchmark["repeatIterations"] * statistics.median(benchmark["metrics"]["timeNs"]["runs"]) / 1e6


def present(result, _expectation):
    return None if result.path.is_file() else "no benchmarkData.json after a passing run"


def names_its_case(result, _expectation):
    found = result.benchmarks
    named = found if isinstance(found, str) else found[0].get("name") if isinstance(found[0], dict) else None
    named = named if isinstance(named, str) else "nothing readable (no name)"
    if SUPPRESSED_PREFIX.sub("", named) != f"measure[{result.case}]":
        return f"the pulled benchmarkData.json names {named}, not measure[{result.case}]"
    return None


def sample_count(result, expectation):
    expected = expectation.samples_of(result.case, result.samples)
    runs = len(result.benchmarks[0]["metrics"]["timeNs"]["runs"])
    return None if expected is None or runs == expected else f"{runs} samples, {expected} expected"


def calibrated(result, _expectation):
    """Calls per sample collapsed: androidx's moving average, inflated by one stall, can fall to one call."""
    short = [b for b in result.benchmarks if _sample_ms(b) < SHORT_SAMPLE_MS]
    return "; ".join(f"{b['name']}: {b['repeatIterations']} calls per sample, {_sample_ms(b):.3f} ms a sample" for b in short) or None


def warmup_near_cap(result, _expectation):
    """A warm-up that probably ran out of time instead of settling."""
    lines = []
    for b in result.benchmarks:
        seconds = b["warmupIterations"] * statistics.median(b["metrics"]["timeNs"]["runs"]) / 1e9
        if seconds >= WARMUP_NEAR_CAP_S:
            lines.append(f"{b['name']}: about {seconds:.1f} s")
    return "; ".join(lines) or None


@dataclasses.dataclass(frozen=True)
class RunFolder:
    """One run as check_run reads it: failed its record's failed entries ({case, code, class, detail}), files its record's digests (None
    before a record exists)."""
    unit: pathlib.Path
    folder: pathlib.Path
    pass_folder: pathlib.Path
    repetition: int
    failed: tuple = ()
    files: dict | None = None
    # energy-samples.yaml's cases while the process still holds them; None reads the file
    sized: dict | None = None
    # the process's hooks have not yet written clocks.yaml, thermal.json and energy.json: their rows wait
    hooks_open: bool = False

    @classmethod
    def recorded(cls, unit, pass_folder, entry):
        """The run a block record's process entry names."""
        return cls(unit, pass_folder / entry["folder"], pass_folder, entry["repetition"], tuple(entry["failed"]), entry["files"])

    @property
    def run(self):
        return run_of(self.unit, self.folder, self.repetition)

    @functools.cached_property
    def order(self):
        """The cases the process launched; None for a host run, whose order.txt has no cases/ beside it."""
        order = paths.Measurement(self.folder).order
        return order.read_text().split() if order.is_file() and paths.Measurement(self.folder).cases.is_dir() else None

    def gave_up(self, case):
        return any(entry["case"] == case for entry in self.failed)

    @property
    def expected(self):
        return [case for case in self.order or () if not self.gave_up(case)]

    @functools.cached_property
    def asked(self):
        """case -> the samples its kept launch ran with, from energy-samples.yaml."""
        samples = paths.Measurement(self.folder).energy_samples
        cases = self.sized if self.sized is not None else read_yaml(samples, missing={}).get("cases") or {}
        return {case: asked_samples(entry) for case, entry in cases.items()}

    def result(self, case):
        return Result(self.run, case, paths.Measurement(self.folder).case(case), self.asked.get(case))

    @functools.cached_property
    def thermal(self):
        return hook_file(paths.Measurement(self.folder).thermal, read_json)

    @functools.cached_property
    def clocks(self):
        return hook_file(paths.Measurement(self.folder).clocks, read_yaml)

    @functools.cached_property
    def energy(self):
        return hook_file(paths.Measurement(self.folder).energy, read_json)

    @functools.cached_property
    def converted(self):
        return hook_file(paths.Measurement(self.folder).json, read_json)

    @property
    def gate(self):
        """thermal.json's gate; None when no gate judged the run or the file cannot be read."""
        return (self.thermal[0] or {}).get("gate")


def hook_file(path, read):
    """A file a hook wrote: (its document, None when absent or unreadable; why it cannot be read, else None)."""
    try:
        return read(path, missing=None), None
    except InputError as error:
        return None, f"unreadable: {error}"


def asked_samples(entry):
    """An energy-samples.yaml case entry's kept count: the relaunch's, else the first launch's."""
    return entry["relaunched"]["samples"] if isinstance(entry.get("relaunched"), dict) else entry["samples"]


def plan_read(_run, expectation):
    """A run held against no plan fails whole: its expected samples and energy captures are unknown."""
    return [(None, expectation.unread, None)] if expectation.unread else []


def every_case_present(run, _expectation):
    return [(case, "no cases/<case>.json for a case the run launched and did not give up on", None)
            for case in run.expected if not paths.Measurement(run.folder).case(case).is_file()]


def no_extra_case(run, _expectation):
    cases = paths.Measurement(run.folder).cases
    launched = set(run.order or ())
    return [(path.stem, "a case file the run did not launch", None) for path in sorted(cases.glob("*.json")) if path.stem not in launched and not paths.litter(path)]


def files_match_record(run, _expectation):
    if run.files is None:
        return []
    now = run_files(run.folder, run.pass_folder)
    named = lambda path: path[len(paths.CASES) + 1:-len(".json")] if path.startswith(f"{paths.CASES}/") else None
    return [(named(path), f"{path}: {'missing' if path not in now else 'not recorded' if path not in run.files else 'its digest differs'}", None)
            for path in sorted(set(now) | set(run.files)) if now.get(path) != run.files.get(path)]


def window_kept_short(run, _expectation):
    """Decision 32: the sizing's record of a window still short after its one relaunch; energy.json's own verdict is energy_judged's."""
    samples = paths.Measurement(run.folder).energy_samples
    cases = read_yaml(samples, missing={}).get("cases") or {}
    return [(case, f"{entry.get('windowSeconds')} s window kept below the minimum", None) for case, entry in cases.items() if entry.get("shortWindow")]


def gave_up(run, _expectation):
    """A case the run gave up on (retries or the discard limit spent) has no measurement, named by its own code; a skip is no case of the plan."""
    return [(entry["case"], f"{entry['class']}: {entry['detail']}" if entry["detail"] else entry["class"], entry["code"])
            for entry in run.failed if entry["class"] != SKIPPED]


def unreadable(why, name):
    """A hook's file that cannot be read fails the whole run, which is then measured again."""
    return [(None, f"{name}: {why}", None)] if why else []


def gated_clocks(run):
    """(clocks.yaml's cases, why it cannot be read) of a gated run, as only the gate discards; None for a run no gate judged."""
    if not run.gate:
        return None
    clocks, why = run.clocks
    return (clocks or {}).get("cases") or {}, why


def clock_capped(run, _expectation):
    """A kept launch that started or ended with a core capped, as the gate's verdict judges a launch (an unreadable thermal.json is ended_hot's)."""
    cases, why = gated_clocks(run) or ({}, None)
    return unreadable(why, paths.CLOCKS) or [(case, described({end: cases[case].get(end) or {} for end in ("start", "end")}), None)
                                             for case in run.expected if case in cases and any(cases[case].values())]


def clocks_unrecorded(run, _expectation):
    """A gated run whose clocks.yaml holds no reading of a kept case: measured before per-case readings were kept, never judged by a guess."""
    cases, why = gated_clocks(run) or ({}, None)
    if not run.gate or why:
        return []
    missing = [case for case in run.expected if case not in cases]
    return [(None, f"{len(missing)} of {len(run.expected)} kept cases without a clock reading; not judged for capped cores", None)] if missing else []


def ended_hot(run, _expectation):
    """A kept launch whose end reading on the gate's sensors is at or above its kept temperature."""
    thermal, why = run.thermal
    gate = run.gate
    if not gate:
        return unreadable(why, paths.THERMAL)
    hot = []
    for case in run.expected:
        end = ((thermal.get("cases") or {}).get(case) or {}).get("end") or {}
        readings = [end[sensor] for sensor in gate.get("sensors") or () if end.get(sensor) is not None]
        if readings and max(readings) >= gate["kept"]:
            hot.append((case, f"ended at {max(readings):.1f} C, at or above {gate['kept']:.1f} C", None))
    return hot


def energy_cases(run):
    energy, _ = run.energy
    return (energy.get("cases") or {}) if isinstance(energy, dict) else {}


def energy_judged(run, expectation):
    """energy.json's verdict, judge() in apps/benchmark-runner/energy/energy.py, the one place energy validity is decided: no valid window,
    no energy."""
    if not expectation.captures:
        return []
    cases = energy_cases(run)
    return [(case, ", ".join(map(str, cases[case].get("invalid") or ())), None) for case in run.expected
            if isinstance(cases.get(case), dict) and cases[case].get("valid") is False]


def energy_written(run, expectation):
    """A case the plan gives an energy capture without an energy.json entry: the energy step failed, or its file cannot be read."""
    wanted = [case for case in run.expected if case in expectation.captured] if expectation.captures else []
    if not wanted:
        return []
    (energy, unread), cases = run.energy, energy_cases(run)
    why = f"{paths.ENERGY_JSON} {unread}" if unread else f"no {paths.ENERGY_JSON}" if energy is None else f"no entry in {paths.ENERGY_JSON}"
    return [(case, why, None) for case in wanted if case not in cases]


def every_case_converted(run, _expectation):
    """A kept case file benchmark.json holds no row of: ConvertKt dropped it (not_in_plan, no_metrics, not_converted, its line says why)."""
    kept = [case for case in run.expected if paths.Measurement(run.folder).case(case).is_file()]
    if not kept:
        return []
    converted, why = run.converted
    rows = {case.get("id") for case in (converted or {}).get("cases") or [] if isinstance(case, dict)}
    return unreadable(why, paths.BENCHMARK_JSON) or [(case, f"no row in {paths.BENCHMARK_JSON}", None) for case in kept if case not in rows]


@dataclasses.dataclass(frozen=True)
class Rule:
    code: str
    scope: str
    severity: str
    check: object
    # reads a file written once the process's hooks closed: theirs, or the conversion's benchmark.json
    after_hooks: bool = False


# in order; check_case stops at a case's first fail, so a later row reads a file the earlier ones accepted
RULES = (
    Rule("no_data", CASE, FAIL, present),
    Rule("result_mismatch", CASE, FAIL, names_its_case),
    Rule("miscalibrated", CASE, FAIL, calibrated),
    Rule("sample_count", CASE, FAIL, sample_count),
    Rule("warmup_near_cap", CASE, NOTE, warmup_near_cap),
    Rule("plan_missing", RUN, FAIL, plan_read),
    Rule("case_missing", RUN, FAIL, every_case_present),
    Rule("case_extra", RUN, NOTE, no_extra_case),
    Rule("files_differ", RUN, FAIL, files_match_record),
    Rule("short_window", PASS, NOTE, window_kept_short),
    Rule(CASE_FAILED, RUN, FAIL, gave_up),
    Rule(TEMPERATURE_DISCARDED, RUN, FAIL, ended_hot, True),
    Rule(CLOCK_CAPPED, RUN, FAIL, clock_capped, True),
    Rule("clocks_unrecorded", RUN, NOTE, clocks_unrecorded, True),
    Rule("energy_case_invalid", RUN, FAIL, energy_judged, True),
    Rule("energy_failed", RUN, FAIL, energy_written, True),
    Rule("not_converted", RUN, FAIL, every_case_converted, True),
)


def check_case(result, expectation):
    """The case rows' findings for one attempt, up to its first fail."""
    findings = []
    for rule in (row for row in RULES if row.scope == CASE):
        detail = rule.check(result, expectation)
        if detail:
            findings.append(Finding(rule.code, CASE, result.run, result.case, detail, rule.severity))
            if rule.severity == FAIL:
                break
    return findings


def failed(findings):
    return [finding for finding in findings if finding.severity == FAIL]


def check_run(run, expectation):
    """check_case for every case the run kept a file of, then the run rows; a host run, with no per-case files, only matches its record."""
    expectation = expectation.planned(paths.RunTree(run.unit).preparation.prepared)
    findings = []
    for case in (case for case in run.expected if paths.Measurement(run.folder).case(case).is_file()):
        findings += check_case(run.result(case), expectation)
    scopes = (RUN, PASS) if expectation.min_window is not None else (RUN,)
    for rule in (row for row in RULES if row.scope in scopes and not (row.after_hooks and run.hooks_open)):
        # each row is (case, detail, its own code or None for the rule's): a gave-up case keeps the code it gave up with
        findings += [Finding(code or rule.code, rule.scope, run.run, case, detail, rule.severity) for case, detail, code in rule.check(run, expectation)]
    return findings


def redone(findings, order):
    """The cases a fail names, each once, in the run's order.txt, its seeded shuffle: what a run launches again, never in another order."""
    named = {finding.case for finding in failed(findings) if finding.case}
    return [case for case in order or () if case in named]
