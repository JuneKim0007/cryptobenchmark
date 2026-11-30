"""perf-repair's source parser on a marked call site of a fixtures/lifecycle source: its line and its lifecycle."""
import re

from perfrepair.dto.lifecycle import Lifecycle
from perfrepair.scope.engines import read_engines
from perfrepair.source.language import of_file
from testkit.flows.perf_repair.names import TESTS

LIFECYCLE = TESTS / "fixtures" / "lifecycle"
CALL = re.compile(r"(\w+)\.getInstance\(\"[^\"]*\"\)")


def site_line(file: str, marker: str) -> int:
    """The line ending `// site: <marker>`."""
    text = (LIFECYCLE / file).read_text()
    return next(n for n, t in enumerate(text.splitlines(), 1) if t.rstrip().endswith(f"// site: {marker}"))


def read(file: str, marker: str) -> Lifecycle:
    """The lifecycle of the marked call; the parser is imported here, so a caller skips first."""
    from perfrepair.scope.lifecycle.read import read_site
    from perfrepair.scope.syntax.parser import parse
    text = (LIFECYCLE / file).read_text()
    line = site_line(file, marker)
    m = CALL.search(text.splitlines()[line - 1])
    site = {"line": line, "call": m.group(0), "engineType": m.group(1)}
    return read_site(parse(text, of_file(file)), site, read_engines()).lifecycle
