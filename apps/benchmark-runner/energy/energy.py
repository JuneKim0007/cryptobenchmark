"""energy.json: joules per case from power-rail traces (measured: Jetpack's timed phase over the process's rails trace; dry: the case's marker)."""
import argparse, functools, json, pathlib, sys

import yaml

from capture import capture  # noqa: E402
from rails import counters, selection  # noqa: E402

# rails_gap: a lost stretch of polls at a window edge widens its interpolation; inside it, only resolution is lost
EDGE_GAP_POLLS, INSIDE_GAP_NS = 3, 1_000_000_000
LOSS_FIELDS = ("railsPacketsSkipped", "railsChunksDiscarded")
# Excluded rails above this share of the summed load: the supply side carries the load, e.g. a USB-limited charger.
EXCLUDED_HIGH = 0.05
# 2: source and kind
# 3: idleBaseline and each window's idleJoules
# 4: rails by raw name, load rails only; excludedSubsystems and each window's excludedRails
SCHEMA_VERSION = 4
# discovery/energy.yaml, written by preflight.py and manafa_session.py, read here and by EnergyCapability.kt (timed)
# 2: idleWindowSeconds and busyWindowSeconds; 3: idleBoottimeNs and the end reading; 4: load rails only, excluded beside
CAPABILITY_VERSION = 4
SOURCE = "rails"
KIND = "measured"
INTERPOLATED, START_ONLY = "interpolated", "idle_start_only"


class NotMeasured(Exception):
    pass


def idle_of(capability):
    """The microjoules idle draws over [start, end] BOOTTIME, from the line between the start and end readings, or the start alone."""
    start = capability["idleMicrowatts"] / 1e9
    t0, t1 = capability["idleBoottimeNs"], capability.get("idleEndBoottimeNs")
    if t0 is None or t1 is None or t1 <= t0:
        return (lambda a, b: start * (b - a)), START_ONLY
    end = capability["idleEndMicrowatts"] / 1e9
    return (lambda a, b: (start + (end - start) * ((a + b) / 2 - t0) / (t1 - t0)) * (b - a)), INTERPOLATED


def window(rails, start, end, idle, operations, minimum=None):
    """rails: the trace's Rails, or the NotMeasured every case of an unread rails trace shares; minimum: run.passes.energy.minWindowSeconds,
    window.py's rule on the measured span; lost polls are rails_gap's alone."""
    if isinstance(rails, NotMeasured):
        raise rails
    if not rails.summed:
        raise NotMeasured("no_rails")
    try:
        per_rail, excluded = ({name: counters.between(samples, start, end) for name, samples in group.items()}
                              for group in (rails.summed, rails.excluded))
    except counters.Uncovered:
        raise NotMeasured("rails_buffer_full" if rails.sealed is not None and end > rails.sealed else "window_uncovered") from None
    except counters.EmptyWindow:
        raise NotMeasured("empty_window") from None
    gross_uj = sum(per_rail.values())
    idle_uj = idle(start, end)
    net_uj = gross_uj - idle_uj
    polls = min(counters.polls_inside(s, start, end) for s in rails.summed.values())
    spacings = [counters.spacing(s, start, end) for s in rails.summed.values()]
    widest = max(w for _, _, w in spacings)
    gap = any(edge > EDGE_GAP_POLLS * poll for poll, edge, _ in spacings) or widest > INSIDE_GAP_NS
    short = minimum is not None and (end - start) / 1e9 < minimum
    share = sum(excluded.values()) / gross_uj if gross_uj > 0 else None
    return {
        "joules": gross_uj / 1e6,
        "netJoules": net_uj / 1e6,
        "idleJoules": idle_uj / 1e6,
        "operations": operations,
        "joulesPerOperation": net_uj / 1e6 / operations if operations else None,
        "windowSeconds": (end - start) / 1e9,
        "polls": polls,
        "shortWindow": short,
        "widestGapSeconds": widest / 1e9,
        "railsGap": gap,
        "rails": {name: uj / 1e6 for name, uj in sorted(per_rail.items())},
        "excludedRails": {name: uj / 1e6 for name, uj in sorted(excluded.items())},
        "excludedShare": share,
        "excludedHigh": share is not None and share > EXCLUDED_HIGH,
    }


def not_measured(reason, operations):
    """The case's record when it has no window to read; manafa's judge reads the same notMeasured."""
    return {"joules": None, "netJoules": None, "idleJoules": None, "operations": operations, "joulesPerOperation": None,
            "windowSeconds": None, "polls": 0, "shortWindow": False, "widestGapSeconds": None, "railsGap": False, "rails": {}, "excludedRails": {},
            "excludedShare": None, "excludedHigh": False, "notMeasured": reason}


def judge(result, rails_responsive):
    reasons = [reason for reason, failed in (
        ("rails_unresponsive", not rails_responsive),
        (result.get("notMeasured"), "notMeasured" in result),
        ("no_operations", "notMeasured" not in result and not result["operations"]),
        ("short_window", result["shortWindow"]),
        ("rails_gap", result["railsGap"]),
        ("net_not_positive", result["netJoules"] is not None and result["netJoules"] <= 0),
    ) if failed]
    if result["joulesPerOperation"] is None and not reasons:
        reasons.append("no_joules_per_operation")
    result.update(valid=not reasons, invalid=reasons)
    return result


def captures(prepared_path):
    prepared = yaml.safe_load(pathlib.Path(prepared_path).read_text()) or {}
    run = capture(prepared.get("run"))
    return {c["id"]: capture(c, run) for c in prepared.get("cases") or []}


def measured_cases(data_path, prepared_path, traces, rails_paths, idle, open_trace, measure=window):
    """Each case's window from its own Jetpack trace, its rails from the process's rails trace that covers it: one per rails session
    (rails_source.py's window), a run measured again in its folder holding several."""
    data = json.loads(pathlib.Path(data_path).read_text())
    wanted = {case for case, capture in captures(prepared_path).items() if capture == "measured"}
    windows = [rails_of(path, open_trace) for path in rails_paths or [None]] if wanted else []
    out = {}
    for benchmark in data["benchmarks"]:
        name = benchmark["name"]
        case_id = name[name.index("[") + 1:-1] if "[" in name and name.endswith("]") else name
        if case_id in wanted:
            out[case_id] = measured_case(benchmark, traces, windows, idle, open_trace, measure)
    return out


def covering(windows, start, end):
    """The (rails, loss) of the first rails session whose samples span [start, end]; else the first, whose window then says why it has none."""
    def spans(rails):
        samples = [s for s in rails.summed.values() if s] if not isinstance(rails, NotMeasured) else []
        return bool(samples) and all(s[0][0] <= start and end <= s[-1][0] for s in samples)
    return next((window for window in windows if spans(window[0])), windows[0])


def rails_of(path, open_trace):
    """(rails, Trace.rails_loss), or (NotMeasured, no loss) for every case when the trace is missing or unreadable."""
    unread = dict.fromkeys(LOSS_FIELDS)
    if path is None or not pathlib.Path(path).is_file():
        return NotMeasured("trace_not_pulled"), unread
    try:
        trace = open_trace(path)
        try:
            loss = trace.rails_loss()
            return sealed(trace.rails(), loss), loss
        finally:
            trace.close()
    except Exception as error:  # a truncated trace fails inside trace_processor
        return NotMeasured(f"trace_unreadable: {one_line(error)}"), unread


def sealed(rails, loss):
    """A rails buffer that discarded once takes no more rails: a window ending past its last sample is rails_buffer_full, not window_uncovered."""
    last = max((samples[-1][0] for samples in rails.summed.values() if samples), default=None)
    return rails._replace(sealed=last) if loss["railsChunksDiscarded"] and last is not None else rails


def measured_case(benchmark, traces, windows, idle, open_trace, measure):
    operations = benchmark.get("repeatIterations", 0) * len(((benchmark.get("metrics") or {}).get("timeNs") or {}).get("runs") or [])
    trace_file = next((o["filename"] for o in benchmark.get("profilerOutputs") or [] if o.get("type") == "PerfettoTrace"), None)
    loss = windows[0][1]
    if trace_file is None or not (pathlib.Path(traces) / trace_file).is_file():
        return not_measured("trace_not_pulled", operations) | {"capture": "measured"} | loss
    offset, slept, path = None, None, pathlib.Path(traces) / trace_file
    try:
        trace = open_trace(path)
        try:
            start, end, offset, slept = timed_window(trace)
        finally:
            trace.close()
        # both traces stamp BOOTTIME of one boot; the offset moves only Jetpack's MONOTONIC slices
        rails, loss = covering(windows, start, end)
        result = measure(rails, start, end, idle, operations)
    except NotMeasured as reason:
        result = not_measured(str(reason), operations)
    except Exception as error:  # a truncated trace fails inside trace_processor; that case alone has no energy
        result = not_measured(f"trace_unreadable: {one_line(error)}", operations)
    return result | {"capture": "measured", "clockOffsetNs": offset, "heatSleepAfterKeptRuns": slept, "traceBytes": path.stat().st_size} | loss


def kept_runs(phase):
    """The runs Jetpack kept: from the last `measurement 0` to the last run after it, whatever heat sleeps came before or after."""
    starts = [i for i, (number, _, _) in enumerate(phase["runs"]) if number == 0]
    if not starts:
        raise NotMeasured("no_measurement_slices")
    kept = phase["runs"][starts[-1]:]
    start, end = kept[0][1], kept[-1][2]
    # Jetpack keeps an attempt it then slept after once its sleeps are spent: these runs may be hot.
    return start, end, any(ts >= start for ts, _ in phase["sleeps"])


def timed_window(trace):
    phases = trace.timed_phases()
    if len(phases) != 1:
        raise NotMeasured(f"timed_phases: {len(phases)}")
    offset = trace.boot_minus_monotonic()
    if offset is None:
        raise NotMeasured("no_clock_snapshot")
    start, end, slept = kept_runs(phases[0])
    return start + offset, end + offset, offset, slept


def one_line(error):
    return " ".join(str(error).split())[:200] or type(error).__name__


def dry_cases(trace_path, calls_path, idle, open_trace, measure=window):
    calls = yaml.safe_load(pathlib.Path(calls_path).read_text()) or {}
    trace = open_trace(trace_path)
    try:
        markers, loss = trace.markers(), trace.rails_loss()
        rail_samples = sealed(trace.rails(), loss)
    finally:
        trace.close()
    out = {}
    for case_id, (start, end) in sorted(markers.items()):
        try:
            if case_id not in calls:
                raise NotMeasured("no_call_count")
            result = measure(rail_samples, start, end, idle, calls[case_id])
        except NotMeasured as reason:
            result = not_measured(str(reason), calls.get(case_id))
        # Markers and rails are both atrace/BOOTTIME in one session: no second clock to disagree with.
        out[case_id] = result | {"capture": "dry", "clockOffsetNs": 0} | loss
    return out


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--capability", required=True)
    ap.add_argument("--prepared")
    ap.add_argument("--benchmark-data")
    ap.add_argument("--traces")
    ap.add_argument("--rails-trace", nargs="+", default=[])
    ap.add_argument("--min-window-seconds", type=float)
    ap.add_argument("--dry-trace")
    ap.add_argument("--dry-calls")
    ap.add_argument("-o", "--out", required=True)
    return ap


def read_cases(a, idle, open_trace, measure=window):
    cases = {}
    if a.benchmark_data:
        cases.update(measured_cases(a.benchmark_data, a.prepared, a.traces, a.rails_trace, idle, open_trace, measure))
    if a.dry_trace:
        cases.update(dry_cases(a.dry_trace, a.dry_calls, idle, open_trace, measure))
    return cases


def report_cases(cases):
    invalid = {c: r["invalid"] for c, r in cases.items() if not r["valid"]}
    print(f"energy:    {len(cases)} cases, {len(cases) - len(invalid)} valid")
    for c, reasons in invalid.items():
        print(f"energy_case_invalid: {c}: {', '.join(reasons)}")
    for c in (c for c, r in cases.items() if r.get("heatSleepAfterKeptRuns")):
        print(f"energy_case_flagged: {c}: Jetpack slept for heat after its kept runs started; they may be hot")
    for c in (c for c, r in cases.items() if r.get("excludedHigh")):
        print(f"energy_case_flagged: {c}: excluded rails {cases[c]['excludedShare']:.0%} of the summed load; the supply side carried load")
    for capture in ("measured", "dry"):
        lost = lambda field: max((r.get(field) or 0 for r in cases.values() if r["capture"] == capture), default=0)
        if lost("railsPacketsSkipped"):
            print(f"rails_packets_skipped: {capture}: the trace reader skipped {lost('railsPacketsSkipped')} rail packets after a dropped packet; "
                  "a window across the loss is rails_gap")
        if lost("railsChunksDiscarded"):
            print(f"rails_buffer_full: {capture}: the rails buffer discarded {lost('railsChunksDiscarded')} chunks and took no more rails; "
                  "every window after that is rails_buffer_full")


def main(argv=None):
    a = parser().parse_args(argv)
    from rails.trace import Trace

    capability = yaml.safe_load(pathlib.Path(a.capability).read_text())
    if capability.get("schemaVersion") != CAPABILITY_VERSION:
        raise SystemExit(f"unsupported_schema_version: energy.yaml: {capability.get('schemaVersion')}, this build reads {CAPABILITY_VERSION}")
    idle, baseline = idle_of(capability)
    measure = functools.partial(window, minimum=a.min_window_seconds)
    cases = {c: judge(r, capability["railsResponsive"]) for c, r in read_cases(a, idle, Trace, measure).items()}
    document = {"schemaVersion": SCHEMA_VERSION, "source": SOURCE, "kind": KIND, "railsResponsive": capability["railsResponsive"],
                "idleBaseline": baseline, "excludedSubsystems": sorted(selection.excluded_subsystems()), "cases": cases}
    pathlib.Path(a.out).write_text(json.dumps(document, indent=1))
    report_cases(cases)
    print(f"idle:      {'interpolated between the start and end readings' if baseline == INTERPOLATED else 'the start reading alone (idle_start_only)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
