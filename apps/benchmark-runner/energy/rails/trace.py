import re

from perfetto.trace_processor import TraceProcessor

from rails import selection

# Kotlin's EnergyWindow.PREFIX; the two change together.
MARKER_PREFIX = "energy:"
JETPACK_TIMED = "Benchmark Time"
JETPACK_THERMAL_SLEEP = "Sleep due to Thermal Throttle"
JETPACK_RUN = "measurement "
# skipped: rail packets whose sequence lost its descriptors; discarded: chunks the rails buffer refused, after which a DISCARD buffer takes
# nothing for the rest of the session
SKIPPED, DISCARDED = "packet_skipped_seq_needs_incremental_state_invalid", "traced_buf_chunks_discarded"
# the stored config lists target_buffer right after name (field order); absent, the data source writes buffer 0
POWER_BUFFER = re.compile(r'name: "android\.power"\s*(?:target_buffer: (\d+))?')


class Trace:

    def __init__(self, path):
        self.processor = TraceProcessor(trace=str(path))

    def close(self):
        self.processor.close()

    def rails(self):
        rows = self.processor.query(
            "select t.name as name, r.display_value as raw, s.display_value as subsystem, c.ts as ts, c.value as value from counter c "
            "join counter_track t on c.track_id = t.id "
            "left join args r on r.arg_set_id = t.source_arg_set_id and r.key = 'raw_name' "
            "left join args s on s.arg_set_id = t.source_arg_set_id and s.key = 'subsystem_name' "
            "where t.name like 'power.%' order by t.name, c.ts")
        tracks = {}
        for r in rows:
            tracks.setdefault((r.name, r.raw, r.subsystem), []).append((r.ts, r.value))
        return selection.split(tracks, selection.excluded_subsystems())

    def rails_buffer(self):
        """The buffer android.power writes into, from the trace's own config; None when it holds no config naming it."""
        rows = list(self.processor.query("select str_value from metadata where name = 'trace_config_pbtxt'"))
        found = POWER_BUFFER.search(rows[0].str_value or "") if rows else None
        return int(found.group(1) or 0) if found else None

    def rails_loss(self):
        """railsPacketsSkipped and railsChunksDiscarded; discarded chunks of the rails buffer alone, of every buffer when the config is absent."""
        buffer = self.rails_buffer()
        rows = self.processor.query(f"select name, idx, value from stats where name in ('{SKIPPED}', '{DISCARDED}')")
        skipped = discarded = 0
        for r in rows:
            if r.name == SKIPPED:
                skipped += int(r.value or 0)
            elif buffer is None or r.idx == buffer:
                discarded += int(r.value or 0)
        return {"railsPacketsSkipped": skipped, "railsChunksDiscarded": discarded}

    def markers(self):
        rows = self.processor.query(
            f"select name, ts, dur from slice where name like '{MARKER_PREFIX}%' and dur > 0")
        return {r.name[len(MARKER_PREFIX):]: (r.ts, r.ts + r.dur) for r in rows}

    def boot_minus_monotonic(self):
        """BOOTTIME - MONOTONIC (time suspended): rails are stamped in BOOTTIME, androidx 1.5.0 phase slices in MONOTONIC."""
        # the first snapshot can lack MONOTONIC, so take the first that has both
        rows = list(self.processor.query(
            "select b.clock_value - m.clock_value as offset from clock_snapshot b join clock_snapshot m "
            "on b.snapshot_id = m.snapshot_id where b.clock_name = 'BOOTTIME' and m.clock_name = 'MONOTONIC' "
            "order by b.snapshot_id limit 1"))
        return rows[0].offset if rows else None

    def timed_phases(self):
        """Each Jetpack timed phase with its numbered measurement runs and its heat sleeps, MONOTONIC, in time order."""
        phases = list(self.processor.query(f"select id, ts, ts + dur as end_ts from slice where name = '{JETPACK_TIMED}' and dur > 0 order by ts"))
        out = []
        for phase in phases:
            children = list(self.processor.query(f"select name, ts, ts + dur as end_ts from slice where parent_id = {phase.id} and dur > 0 order by ts"))
            runs = [(int(c.name[len(JETPACK_RUN):]), c.ts, c.end_ts) for c in children
                    if c.name.startswith(JETPACK_RUN) and c.name[len(JETPACK_RUN):].isdigit()]
            sleeps = [(c.ts, c.end_ts) for c in children if c.name == JETPACK_THERMAL_SLEEP]
            out.append({"start": phase.ts, "end": phase.end_ts, "runs": runs, "sleeps": sleeps})
        return out
