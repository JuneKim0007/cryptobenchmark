"""energy.json's report: its cases counted, each case's energy_case_invalid and energy_case_flagged lines, the rails lost per capture. The one
writer of those lines, so a case's lines are regenerated from its entry, never read back from text."""
from cryptobench.shared.document.document import read_json
from cryptobench.shared.errors.failures import EnergyError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.stdout import label, line

CAPTURES = ("measured", "dry")


def cases(energy_json):
    """energy.json's per-case entries, {} without the file; a damaged file is an EnergyError, the guarded energy failure."""
    try:
        return read_json(energy_json, missing={}).get("cases") or {}
    except InputError as error:
        raise EnergyError(str(error)) from error


def invalid(entries):
    """{case: its invalid reasons} of the entries judge() found invalid."""
    return {case: entry.get("invalid") or [] for case, entry in entries.items() if entry.get("valid") is False}


def case_lines(entries):
    """Every invalid case's line, then each heat flag, then each excluded-rails flag."""
    return ([f"energy_case_invalid: {case}: {', '.join(reasons)}" for case, reasons in invalid(entries).items()]
            + [f"energy_case_flagged: {case}: Jetpack slept for heat after its kept runs started; they may be hot"
               for case, entry in entries.items() if entry.get("heatSleepAfterKeptRuns")]
            + [f"energy_case_flagged: {case}: excluded rails {entry['excludedShare']:.0%} of the summed load; the supply side carried load"
               for case, entry in entries.items() if entry.get("excludedHigh")])


def loss_lines(entries):
    """Per capture, the most rail packets the trace reader skipped and the most chunks the rails buffer discarded."""
    out = []
    for capture in CAPTURES:
        lost = lambda field: max((entry.get(field) or 0 for entry in entries.values() if entry.get("capture") == capture), default=0)
        if lost("railsPacketsSkipped"):
            out.append(f"rails_packets_skipped: {capture}: the trace reader skipped {lost('railsPacketsSkipped')} rail packets after a dropped "
                       "packet; a window across the loss is rails_gap")
        if lost("railsChunksDiscarded"):
            out.append(f"rails_buffer_full: {capture}: the rails buffer discarded {lost('railsChunksDiscarded')} chunks and took no more rails; "
                       "every window after that is rails_buffer_full")
    return out


def reported(entries):
    """The entries one energy.py or manafa_session.py call judged, logged."""
    process_log.echo()(line(label("energy"), f"{len(entries)} cases, {len(entries) - len(invalid(entries))} valid"))
    for text in case_lines(entries) + loss_lines(entries):
        process_log.coded(text)
