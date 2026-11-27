"""closure: the cryptobench modules some Python files import, transitively, with every package __init__ an import runs."""
from __future__ import annotations

import ast
import functools
from pathlib import Path

PACKAGE = "cryptobench"


def _module_file(library: Path, parts) -> Path | None:
    base = library.joinpath(*parts)
    return next((path for path in (base.with_suffix(".py"), base / "__init__.py") if path.is_file()), None)


def _named(node, here) -> list[list[str]]:
    """The dotted names an import statement can load, as parts: a module, or a name inside one."""
    if isinstance(node, ast.Import):
        return [a.name.split(".") for a in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    base = (here[:len(here) - node.level + 1] if node.level else []) + (node.module.split(".") if node.module else [])
    return [base + [a.name] for a in node.names] + [base]


@functools.lru_cache(maxsize=4096)
def _statements(path: Path, _stamp) -> tuple:
    """A file's import statements; the stamp (mtime, size) keys a reparse after an edit."""
    return tuple(node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, (ast.Import, ast.ImportFrom)))


def _loaded(library: Path, parts) -> list[Path]:
    """Every file importing parts runs: each package __init__ on the way and the module itself, if it is a cryptobench one."""
    if not parts or parts[0] != PACKAGE:
        return []
    return [file for n in range(1, len(parts) + 1) if (file := _module_file(library, parts[:n]))]


_REACHED = {}


def _stamps(paths) -> tuple | None:
    """Each path with its mtime and size; None once one is gone."""
    try:
        return tuple((path, (stat := path.stat()).st_mtime_ns, stat.st_size) for path in paths)
    except FileNotFoundError:
        return None


def closure(library: Path, files) -> list[Path]:
    """library: the folder holding cryptobench/; files: the starting .py files. The cryptobench files they reach, sorted, the starting ones
    left out; walked again only when one of the files read last time changed."""
    key = (Path(library).resolve(), tuple(sorted(Path(f).resolve() for f in files)))
    kept = _REACHED.get(key)
    if kept and _stamps(path for path, _, _ in kept[0]) == kept[0]:
        return kept[1]
    reached = _walked(library, files)
    _REACHED[key] = (_stamps([*key[1], *reached]), reached)
    return reached


def _walked(library: Path, files) -> list[Path]:
    root = library.resolve()
    start = {Path(f).resolve() for f in files}
    parts_of = lambda path: list(path.relative_to(root).with_suffix("").parts) if path.is_relative_to(root) else []
    # a starting module's own packages run when it is imported
    seen, todo = set(), [*start, *(file.resolve() for path in start for file in _loaded(library, parts_of(path)))]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        stat = path.stat()
        for node in _statements(path, (stat.st_mtime_ns, stat.st_size)):
            for named in _named(node, parts_of(path)[:-1]):
                todo += [file.resolve() for file in _loaded(library, named) if file.resolve() not in seen]
    return sorted(seen - start)
