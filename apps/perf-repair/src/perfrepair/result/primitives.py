"""rows + measurements + run-level screen statuses → the primitives table: one line per primitive, input sizes as columns."""
from __future__ import annotations

from collections import defaultdict

from ..dto import PrimitiveRow, Summary
from ..dto.grouping_items import Item
from cryptobench.shared.catalogue.item_id import qualified
from ..dto.metrics import METRICS
from ..dto.primitives import PrimitiveLine, PrimitivesTable, column, rounded
from ..dto.screen import Verdict
from cryptobench.shared.errors.input_error import InputError

WORK_FIELDS = ("type", "algorithm", "provider", "operation", "keySize", "phase", "variant")
Cells = dict[int | None, dict[str, Summary]]


class NotScreened(InputError):
    """names: every measured primitive without a verdict; path: the file that lists them, once the caller knows it."""

    def __init__(self, names: tuple[str, ...], path=None):
        where = f"; all in {path}" if path else ""
        super().__init__(f"primitive_not_screened: {len(names)} measured primitives have no screen.json verdict, first "
                         f"{names[0]}: the benchmark measured cases grouping/items.json does not hold{where}", path)
        self.names = names


def statuses(items: list[Item], screen: dict[int, Verdict]) -> dict[str, str]:
    """screen.json's run-level status by qualified name; no groups.json needed, so the device stage can build it."""
    return {i.qualified: screen[i.id].status for i in items if i.id in screen}


def _order(values: tuple) -> tuple:
    return tuple((v is None, "" if v is None else v) for v in values)


def _line(key: tuple, cells: Cells, sizes: dict[str, list[int | None]]) -> PrimitiveLine:
    medians = {column(m, size): rounded(cells[size][m].median) if m in cells.get(size, {}) else None
               for m, found in sizes.items() for size in found}
    return PrimitiveLine(*key, medians, {m: _fewest_runs(cells, m) for m in sizes}, {m: _noisiest(cells, m) for m in sizes})


def _fewest_runs(cells: Cells, metric: str) -> int | None:
    return min((by[metric].n for by in cells.values() if metric in by), default=None)


def _noisiest(cells: Cells, metric: str) -> float | None:
    """The noisiest input size speaks for the line."""
    return rounded(max((by[metric].cv for by in cells.values() if metric in by and by[metric].cv is not None), default=None))


def _grouped(rows: list[PrimitiveRow], measurements: dict[str, dict[str, Summary]],
             status_of: dict[str, str]) -> dict[tuple, Cells]:
    unscreened = sorted({n for n in (qualified(r.type, r.algorithm, r.provider) for r in rows) if n not in status_of})
    if unscreened:
        raise NotScreened(tuple(unscreened))
    grouped: dict[tuple, Cells] = defaultdict(dict)
    for r in rows:
        name = qualified(r.type, r.algorithm, r.provider)
        key = (*(getattr(r, f) for f in WORK_FIELDS), status_of[name])
        if r.inputSize in grouped[key]:
            raise InputError(f"primitive_line_collision: {r.rowId} repeats {key} at input size {r.inputSize}")
        grouped[key][r.inputSize] = measurements.get(r.rowId) or {}
    return grouped


def _sizes(grouped: dict[tuple, Cells]) -> dict[str, list[int | None]]:
    """Per metric with runs, the input sizes it was measured at, the size-less column last."""
    found = {m.name: {size for cells in grouped.values() for size, by in cells.items() if m.name in by} for m in METRICS}
    return {m: sorted(s, key=lambda size: _order((size,))) for m, s in found.items() if s}


def build_table(rows: list[PrimitiveRow], measurements: dict[str, dict[str, Summary]],
                status_of: dict[str, str]) -> PrimitivesTable:
    """Every measured row, deprecated ones included with their status: a site's current call needs its own line."""
    grouped = _grouped(rows, measurements, status_of)
    sizes = _sizes(grouped)
    columns = tuple(column(m, size) for m, ordered in sizes.items() for size in ordered)
    return PrimitivesTable(columns, tuple(sizes), tuple(_line(k, grouped[k], sizes) for k in sorted(grouped, key=_order)))
