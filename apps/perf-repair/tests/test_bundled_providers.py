"""The bundled-providers catalog: the packaged file loads, agrees with libraries.yaml, and each bad row is one problem."""
import re

import pytest
import yaml

from perfrepair.app.facts.dependencies import read_libraries
from perfrepair.catalog.bundled_providers import BundledCatalog, BundledCatalogError, catalog_problems

ROW = {"artifact": "g:a", "provider": "Aaa", "create": "g.Aaa#make", "source": "S"}


def doc(*rows):
    return {"schemaVersion": 1, "sources": {"S": "https://example.org"}, "providers": list(rows)}


def packaged_disagreements(_tmp_path):
    libraries, rows = read_libraries(), BundledCatalog.load().rows
    wrong = [artifact for artifact, row in rows.items()
             if next(lib for lib in libraries if lib.group == artifact.split(":")[0] and artifact.split(":")[1].startswith(lib.name)).providerName != row.provider]
    return len(rows) > 0, wrong


def loaded(text):
    def read(tmp_path):
        path = tmp_path / "b.yaml"
        path.write_text(text)
        try:
            BundledCatalog.load(path)
        except BundledCatalogError as e:
            return str(e)
    return read


def one_problem(change, problem):
    return lambda _t: (lambda found: (len(found), found[0].startswith(f"providers[0]: {problem}")))(catalog_problems(doc({**ROW, **change}))), (1, True)


# id, the read, its value; a string value is a pattern the refusal's message matches
ROWS = [
    ("each-row-names-the-provider-libraries-yaml-gives", packaged_disagreements, (True, [])),
    *((f"bad-row-{problem}", *one_problem(change, problem)) for change, problem in [
        ({"artifact": "g:a:1"}, "artifact 'g:a:1' is not group:name"),
        ({"create": "Aaa"}, "create 'Aaa' is not Class or Class#factory"),
        ({"alias": "a b"}, "alias 'a b' is not a name without whitespace"),
        ({"minSdk": 0}, "minSdk 0 is not a positive integer"),
        ({"minSdk": True}, "minSdk True is not a positive integer"),
        ({"blocked": " "}, "blocked is blank"),
        ({"source": "T"}, "source 'T' is not in sources"),
        ({"version": "1"}, "unknown key version"),
        ({"create": None}, "no create"),
        ({"artifact": "g:a\n"}, "artifact"),
        ({"create": "g.Aaa\n"}, "create"),
        ({"alias": "X\n"}, "alias")]),
    ("create-and-names-follow-the-bundled-rule", lambda _t: catalog_problems(doc({**ROW, "create": "é.B#make", "alias": "\u2003x", "provider": "中"})), []),
    ("duplicate-artifact-is-a-problem", lambda _t: catalog_problems(doc({**ROW, "alias": "X"}, {**ROW, "alias": "X"})), ["duplicate artifact g:a"]),
    ("shared-alias-is-not", lambda _t: catalog_problems(doc({**ROW, "alias": "X"}, {**ROW, "artifact": "g:b", "alias": "X"})), []),
    ("bad-file-raises-every-problem-at-once", loaded(yaml.safe_dump(doc({**ROW, "create": "Aaa", "minSdk": -1}))), "create 'Aaa'.*minSdk -1"),
    ("schema-version-2", loaded("schemaVersion: 2\n"), "schemaVersion is not 1"),
    ("schema-version-true", loaded("schemaVersion: true\n"), "schemaVersion is not 1"),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_catalog(tmp_path, read, value):
    found = read(tmp_path)
    if isinstance(value, str):
        assert found is not None and re.search(value, found), found
    else:
        assert found == value
