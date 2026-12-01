"""perf-repair's source parser on marked call sites (`// site: <marker>`) of the fixture sources: their sites, lines and lifecycles."""
import re
from pathlib import Path

from perfrepair.dto.lifecycle import Lifecycle
from perfrepair.scope.engines import read_engines
from perfrepair.source.language import of_file
from testkit.flows.perf_repair.names import TESTS

LIFECYCLE = TESTS / "fixtures" / "lifecycle"
CALL = re.compile(r"(\w+)\.getInstance\(\"([^\"]*)\"\)")
MARKER = re.compile(r"// site: (\w+)")


def sites(folder: Path, file: str, provider: str | None = None, resolution: str = "resolved", algorithm: bool = False) -> dict[str, dict]:
    """Each marked call of folder/file as a site, by marker; algorithm: the call's own name is the resolved algorithm."""
    out = {}
    for n, text in enumerate((folder / file).read_text().splitlines(), 1):
        if marker := MARKER.search(text):
            m = CALL.search(text)
            out[marker.group(1)] = {"file": file, "line": n, "call": m.group(0), "engineType": m.group(1),
                                    "resolvedAlgorithm": m.group(2) if algorithm else None, "resolvedProvider": provider,
                                    "resolution": resolution}
    return out


def site_line(file: str, marker: str) -> int:
    return sites(LIFECYCLE, file)[marker]["line"]


def read(file: str, marker: str, settled: bool = False) -> Lifecycle:
    """The lifecycle of a fixtures/lifecycle marked call, settled or as read; the parser is imported here, so a caller skips first."""
    from perfrepair.scope.lifecycle.read import read_site
    from perfrepair.scope.lifecycle.settle import settle
    from perfrepair.scope.syntax.parser import parse
    reading = read_site(parse((LIFECYCLE / file).read_text(), of_file(file)), sites(LIFECYCLE, file)[marker], read_engines())
    return settle(reading, read_engines()) if settled else reading.lifecycle
