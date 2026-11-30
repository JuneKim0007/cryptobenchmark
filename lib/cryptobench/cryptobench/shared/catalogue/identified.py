"""Which effective entries the algorithm catalogues identify: the one split the guide and discovery's count read; an entry no catalogue
names is listed, never silently dropped."""
from __future__ import annotations

from cryptobench.shared.catalogue.algorithms import algorithm_id, algorithms
from cryptobench.shared.catalogue.names import Names, fold
from cryptobench.shared.document.document import DocumentKind
from cryptobench.shared.settings import effective_view

UNIDENTIFIED_DOC = DocumentKind("unidentified", 1)


def split(effective: dict) -> tuple[list[tuple[str, str, str, str]], list[dict]]:
    """(provider, type, name, catalogue id) of each identified entry, and {provider, type, name} of each the catalogues do not name."""
    names, known = Names.load(), {fold(e.id) for e in algorithms().entries}
    found, unknown = [], []
    for provider, types in (effective.get("providers") or {}).items():
        for engine_type, entries in types.items():
            for key in entries:
                name = effective_view.entry_name(key)
                identifier = algorithm_id(engine_type, names.canonical(engine_type, name).name)
                if fold(identifier) in known:
                    found.append((provider, engine_type, name, identifier))
                else:
                    unknown.append({"provider": provider, "type": engine_type, "name": name})
    return found, unknown
