"""files.read_jsonl for its three readers, and the sink's repair of a cut events line through the perf-repair views."""
import pytest

from cryptobench.shared.paths import RunTree
from cryptobench.shared.paths import EVENTS
from perfrepair import failure
from perfrepair.files import read_jsonl
from perfrepair.log import attach
from cryptobench.shared.log.emit import emit
from perfrepair.log.read import Follower, read_events
from perfrepair.validation.events import validate_events

CUT_LINE = '{"schemaVersion": 1, "ts": "2026'


# id, the file's text -> the records read (line, record), the cut lines, the bad lines and whether it ends partial
@pytest.mark.parametrize("text, read", [
    pytest.param('{"n": 1}\n' + CUT_LINE + '\n{"n": 2}\n{"n": 3}\n', ([(1, {"n": 1}), (3, {"n": 2}), (4, {"n": 3})], [2], [], False),
                 id="a-cut-line-is-skipped-and-the-lines-after-it-read"),
    pytest.param('{"n": 1}\n{"n": 1}}\nnot json\n{"n": 2', ([(1, {"n": 1})], [], [2, 3], True), id="a-line-that-is-no-cut-prefix-is-bad-not-skipped"),
])
def test_read_jsonl(tmp_path, text, read):
    (tmp_path / "a.jsonl").write_text(text)
    found = read_jsonl(tmp_path / "a.jsonl")
    assert (found.records, found.cut, [n for n, _ in found.bad], found.partial) == read


def test_the_sink_repairs_a_cut_events_line_and_says_so(tmp_path, logger):
    attach()
    failure.reported(lambda: (attach(tmp_path), emit("x", "y", "end"))[1])
    events = RunTree(tmp_path).log.events
    events.write_text(events.read_text() + CUT_LINE)
    attach()
    failure.reported(lambda: (attach(tmp_path), emit("x", "z", "end"))[1])
    read = read_events(events)
    repaired = [e for e in read if e.data.get("code") == "append_repaired"]
    assert [e.data["file"] for e in repaired] == [EVENTS] and [e.step for e in read if e.event == "end"] == ["y", "z"]
    assert validate_events(events) == [] and any(line.startswith("append_repaired run log: warn: ")
                                                for line in (RunTree(tmp_path).log.status).read_text().splitlines())
    assert [e.step for e in Follower(events, from_start=True).poll() if e.event == "end"] == ["y", "z"]
