"""The Kotlin file a Python mirror reads, through names_check's MIRRORS rows: the one table of Python copies of Kotlin values."""
import re

from names_check import MIRRORS

from cryptobench.shared import paths


def _row(name):
    rows = [row for row in MIRRORS if name in (row[1], f"{row[0]}.{row[1]}")]
    assert len(rows) == 1, f"{name}: {len(rows)} MIRRORS rows name it; add one to tools/module-isolation/names_check.py"
    return rows[0]


def kotlin_source(name) -> str:
    """The text of the Kotlin file the MIRRORS row of name (NAME, or module.NAME) reads; a (module, source set, file) triple names a
    file no row mirrors yet."""
    where = name if isinstance(name, tuple) else _row(name)[2]
    return paths.repo().kotlin_source(*where).read_text(encoding="utf-8")


def kotlin_value(name) -> tuple:
    """The groups the MIRRORS row of name matches in its Kotlin file."""
    _module, _name, _where, pattern = _row(name)
    found = re.search(pattern, kotlin_source(name))
    assert found is not None, f"{name}: the Kotlin file has no {pattern}"
    return found.groups()
