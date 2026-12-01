from dataclasses import replace

from cryptobench.shared.log.emit import EVENT_ATTR
from perfrepair.dto import PrimitiveRow, Summary
from perfrepair.dto.prompt import SystemPrompt, TaskPrompt

SYSTEM = SystemPrompt("test", "SYS")


def task(text, item="x"):
    return TaskPrompt("test", text, item)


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


def record_data(record) -> dict:
    """A crypto_log record's data: its code, input and source."""
    return getattr(record, EVENT_ATTR)["data"]
