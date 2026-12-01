import importlib
from pathlib import Path

import pytest

from perfrepair.scope.build import build_scopes
from perfrepair.scope.syntax import parser
from perfrepair.source.language import JAVA, KOTLIN

ROOT = Path(__file__).parents[1] / "src" / "perfrepair"
SITE = {"file": "Box.java", "line": 3, "call": "Cipher.getInstance(\"A\")", "engineType": "Cipher",
        "resolvedAlgorithm": "A", "resolvedProvider": "P", "resolution": "default"}
BOX = "class Box {\n  byte[] f(byte[] d, Key k) throws Exception {\n    Cipher c = Cipher.getInstance(\"A\");\n" \
      "    c.init(Cipher.ENCRYPT_MODE, k);\n    return c.doFinal(d);\n  }\n}\n"


@pytest.fixture
def no_parser(monkeypatch):
    real = importlib.import_module

    def refuse(name, *a, **kw):
        if name.startswith("tree_sitter"):
            raise ImportError(f"No module named {name!r}")
        return real(name, *a, **kw)

    parser._parser.cache_clear()
    monkeypatch.setattr(importlib, "import_module", refuse)
    yield
    parser._parser.cache_clear()


def test_a_missing_parser_is_raised_never_read_another_way(no_parser):
    assert parser.available() is False
    with pytest.raises(parser.ParserMissing):
        parser.parse("class A {}", JAVA)


# id, whether the parser is installed -> the Box site's lifecycle (status, reasons, step calls), its function span and the statuses
@pytest.mark.parametrize("parser_present, scoped", [
    pytest.param(False, (("unsupported", ("parser_missing",), []), ("f", 2, 6), {"unsupported": 1}),
                 id="a-missing-parser-makes-the-lifecycle-unsupported-and-keeps-the-scope"),
    pytest.param(True, (("bounded", (), ["init", "doFinal"]), ("f", 2, 6), {"bounded": 1}), id="with-the-parser-the-site-is-bounded"),
])
def test_build_scopes(request, tmp_path, parser_present, scoped):
    if parser_present:
        pytest.importorskip("tree_sitter_java")
    else:
        request.getfixturevalue("no_parser")
    (tmp_path / "Box.java").write_text(BOX)
    scoping = build_scopes("demo", tmp_path, [SITE])
    [scope] = scoping.scopes
    lc = scope.lifecycle
    assert ((lc.status, lc.reasons, [t.call for t in lc.steps]), (scope.function, scope.start, scope.end), scoping.statuses()) == scoped


def test_nodes_carry_neutral_kinds_lines_and_no_comments():
    pytest.importorskip("tree_sitter_kotlin")
    root = parser.parse("// c\nfun f() = A.b(1)\n", KOTLIN)
    kinds = [(n.kind, n.line) for n in root.walk() if n.kind in ("call", "method", "literal")]
    assert kinds == [("method", 2), ("call", 2), ("literal", 2)]
    assert all(n.type not in ("line_comment", "comment") for n in root.walk())
