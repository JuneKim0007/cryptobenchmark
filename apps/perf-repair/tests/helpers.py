import logging
import re
import shutil
from dataclasses import replace
from contextlib import contextmanager
from pathlib import Path

import yaml

from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.paths import RunTree
from perfrepair.ai.log.attempt_log import read_log
from perfrepair.dto import PrimitiveRow, Summary
from perfrepair.dto.prompt import SystemPrompt, TaskPrompt
from perfrepair.ai.runtime.prompt import PromptLibrary
from perfrepair.dto.perf_mode import PerfMode
from cryptobench.shared.log.emit import EVENT_ATTR
from cryptobench.shared.log.sink import to_event
from perfrepair.result.modes import mode_of

FIRST_CANDIDATE = re.compile(r"^  (C\d+) = ", re.M)
FIRST_OPTION = re.compile(r"^  (R\d+) = ", re.M)


def first_candidate(task, *_):
    """A Select model that takes code's first candidate, or none when code has none."""
    if task.name == "review":
        return {"tool": "verdict", "args": {"verdict": "accept", "reason": "agrees"}}
    found = FIRST_CANDIDATE.search(task.text) or ("CANDIDATES (best" in task.text and FIRST_OPTION.search(task.text))
    return {"tool": "submit", "args": {"option": found.group(1) if found else "none", "reason": "faster"}}


def logged(device, job):
    """log/ai/<job>.yaml's attempts; none when the job never ran."""
    path = RunTree(device).log.ai(job)
    return read_log(path)["attempts"] if path.is_file() else []


def model_calls(device, job, app=None):
    return sum(len(a["turns"]) for a in logged(device, job) if app is None or a.get("app") == app)


FIXTURE_DEVICE = Path(__file__).parent / "fixtures" / "results" / "test-api36-00000000"
LIBRARY = PromptLibrary.load()
GENERIC = mode_of(PerfMode(overall=True))
# what most fixtures measure; generic needs every metric
TIMING = PerfMode(("latency", "throughput"))


class AnyEvidence(PerfMode):
    """Every metric given and none required: a fixture about something else than missing evidence."""

    @property
    def required(self):
        return ()


ANY_EVIDENCE = AnyEvidence()
LATENCY = mode_of(PerfMode(("latency",)))
LATENCY_ALLOC = mode_of(PerfMode(("latency", "memAlloc")))


def with_results(folder):
    """folder as a device folder: the recorded benchmark results copied in, since perf-repair writes beside them."""
    shutil.copytree(FIXTURE_DEVICE, folder, dirs_exist_ok=True)
    return folder


def ran_with(folder, config):
    """effective.yaml's generatedFrom.layers as :config records a file without layers: the stored benchmark read config as it is now."""
    effective = RunTree(folder).configuration.effective
    document = yaml.safe_load(effective.read_text())
    document["generatedFrom"]["layers"] = [{"path": Path(config).name, "sha256": file_digest(config)}]
    effective.write_text(yaml.safe_dump(document, sort_keys=False))


SYSTEM = SystemPrompt("test", "SYS")


def task(text, item="x"):
    return TaskPrompt("test", text, item)


def library_with(texts):
    """The packaged prompts with the named ones replaced by text."""
    unknown = sorted(set(texts) - set(LIBRARY.entries))
    assert not unknown, f"prompt_unknown: {unknown}"
    return PromptLibrary(LIBRARY.entries, {**LIBRARY.texts, **texts},
                         {**LIBRARY.sources, **{name: Path(f"<{name}>") for name in texts}})


def label_charter(schema):
    return library_with({"parse/algorithm-classify": "SYS"}).charter("parse/algorithm-classify", schema)


def row(rid, provider, algorithm="ALG-A", type_="TypeA", key_kind="secret", key_size=128, input_size=64,
        operation="OP1", variant="notFixed"):
    return PrimitiveRow(rid, type_, algorithm, provider, operation, key_size, input_size, "WARM", key_kind, variant=variant)


def summary(median, spread=1.0, n=50):
    """One process of n runs spread evenly over median ± spread, so the median is exact."""
    runs = tuple(median + spread * (2 * i / (n - 1) - 1) for i in range(n)) if n > 1 else (float(median),)
    return Summary(median, median - spread, median + spread, 0.01, n, median - spread / 4, median + spread / 4, (runs,))


def measured_alike(names):
    """One row per qualified name at one configuration, every median equal: a fixture about anything but the numbers."""
    rows = [replace(row(f"r{n}", q.split("|")[2], algorithm=q.split("|")[1], type_=q.split("|")[0], key_size=None,
                        input_size=None), parameters={}) for n, q in enumerate(names)]
    return rows, {r.rowId: {"timeNs": summary(100, n=2)} for r in rows}


QUIET = {"echo": lambda _: None}


CATALOG = {"source": "packaged", "sha256": "0" * 64}


@contextmanager
def captured_events():
    """Every event emitted inside the block, as the sink would write it, without a device folder."""
    events = []

    class Capture(logging.Handler):
        def emit(self, record):
            if getattr(record, EVENT_ATTR, None) is not None:
                events.append(to_event(record, "r1"))

    handler, logger = Capture(logging.DEBUG), logging.getLogger("cryptobench.event")
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield events
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def guide_ends(events):
    """Each guide step the events end: (step, outcome, code), the code a stop's."""
    return [(e.step, e.outcome, e.data.get("code") or (e.detail or "").split(":")[0] if e.outcome == "stop" else None)
            for e in events if e.stage == "guide" and e.event == "end"]


def record_data(record) -> dict:
    """A crypto_log record's data: its code, input and source."""
    from cryptobench.shared.log.emit import EVENT_ATTR
    return getattr(record, EVENT_ATTR)["data"]
