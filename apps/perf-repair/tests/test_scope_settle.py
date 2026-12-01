import re
from dataclasses import replace

import pytest

from perfrepair.ai.select.render import _lifecycle
from perfrepair.dto.lifecycle import Lifecycle, Requirement, Settled
from perfrepair.dto.replacement import required_risks
from perfrepair.dto.site import SCOPES_SCHEMA_VERSION, Scope, scope_id
from perfrepair.scope.engines import read_engines
from perfrepair.scope.facts import settled_key_source
from perfrepair.source.language import of_file
from perfrepair.validation.app import validate_scopes
from testkit.parser_reader import LIFECYCLE, site_line

pytest.importorskip("tree_sitter")
pytest.importorskip("tree_sitter_java")
pytest.importorskip("tree_sitter_kotlin")

from perfrepair.scope.build import build_scopes  # noqa: E402
from perfrepair.scope.lifecycle.read import read_site  # noqa: E402
from perfrepair.scope.lifecycle.settle import settle  # noqa: E402
from perfrepair.scope.syntax.parser import parse  # noqa: E402

F = LIFECYCLE
CALL = re.compile(r"(\w+)\.getInstance\(\"[^\"]*\"\)")
APP, FILE = "app-1", "src/Box.java"
OPEN_KEY = Requirement("key", "field", 2, 11)
SID = scope_id(APP, FILE, "f", 10, "X.getInstance()")


def site(file: str, marker: str) -> dict:
    n = site_line(file, marker)
    m = CALL.search((F / file).read_text().splitlines()[n - 1])
    return {"file": file, "line": n, "call": m.group(0), "engineType": m.group(1), "resolvedAlgorithm": None,
            "resolvedProvider": None, "resolution": "resolved"}


def settled(file: str, marker: str, name: str = "key") -> Settled | None:
    text, s = (F / file).read_text(), site(file, marker)
    lc = settle(read_site(parse(text, of_file(file)), s, read_engines()), read_engines())
    return lc.origin_of(name).settled


def scope(lifecycle: Lifecycle, key_source: str = "unknown") -> Scope:
    return Scope(SID, APP, FILE, 10, "X.getInstance()", "f", 9, 20, "X", None, None, "resolved", keySource=key_source, lifecycle=lifecycle)


def lifecycle(*requirements) -> Lifecycle:
    return Lifecycle("bounded", (), "local", (), requirements)


def settled_at(file, marker, name="key"):
    """The settled origin, line and that line's source; None when settlement leaves the requirement alone."""
    done = settled(file, marker, name)
    return done and (done.origin, done.line, (F / file).read_text().splitlines()[done.line - 1].strip())


# id, a marked site and the requirement -> what settlement made of it (None: left alone)
@pytest.mark.parametrize("file, marker, name, outcome", [
    pytest.param("Vault.java", "call_key", "key", ("keystore", 27, 'return store.getKey("a", null);'),
                 id="a-private-helper-returning-one-closed-origin"),
    pytest.param("Ledger.kt", "expression_body", "key", ("literal", 4, "private fun literalKey() = byteArrayOf(1, 2)"),
                 id="a-kotlin-expression-body-returns-its-expression"),
    pytest.param("Vault.java", "closed_paths", "key", ("keystore", 113, 'return store.getKey("g", null);'),
                 id="every-path-closing-one-way"),
    *(pytest.param(file, marker, name, None, id=f"left-alone-{marker}") for file, marker, name in (
        ("Vault.java", "field_key", "key"), ("Vault.java", "opaque_key", "key"), ("Ledger.kt", "returned_open", "key"),
        ("Vault.java", "public_key", "key"), ("Vault.java", "no_caller", "key"), ("Vault.java", "closed", "key"),
        ("Vault.java", "over_budget", "key"), ("Vault.java", "cut_path", "key"), ("Vault.java", "array_size", "parameters"),
        ("Vault.java", "join", "input"), ("Vault.java", "branch", "key"))),
])
def test_settle(file, marker, name, outcome):
    assert settled_at(file, marker, name) == outcome


def test_a_settled_key_reaches_the_scope_document_and_its_risks():
    s = site("Vault.java", "call_key")
    scoping = build_scopes(APP, F, [s])
    found = scoping.scopes[0]
    assert found.keySource == "keystore" and "key_compatibility" in required_risks(found)
    assert validate_scopes(scoping.document(APP), scoping.lines) == []
    assert Scope.from_json(found.to_json()) == found


# id, the open key requirement's settled origin and the patterns' view -> the scope's key source
@pytest.mark.parametrize("origin, view, source", [
    pytest.param("generated", "keystore", "keystore", id="a-closed-view-stays"),
    pytest.param("generated", "unknown", "generated", id="an-unknown-view-takes-the-settled-origin"),
    pytest.param("generated", "parameter", "generated", id="a-parameter-view-takes-the-settled-origin"),
    pytest.param("decoded", "unknown", "unknown", id="a-decoded-key-is-no-key-source"),
])
def test_settled_key_source(origin, view, source):
    assert settled_key_source(lifecycle(replace(OPEN_KEY, settled=Settled(origin, 3))), view) == source


def test_a_settled_storage_key_declares_key_compatibility():
    assert "key_compatibility" in required_risks(scope(lifecycle(OPEN_KEY), "storage"))


def test_site_replace_shows_what_code_settled():
    text = "\n".join(_lifecycle(scope(lifecycle(replace(OPEN_KEY, settled=Settled("keystore", 4))))))
    assert text.splitlines()[-1] == "  key: field (line 2), taken at line 11; settled: keystore, line 4"


SETTLED_ROW = {**vars(OPEN_KEY), "depth1": [], "settled": {"origin": "keystore", "line": 3, "source": "code"}}


def scopes_doc(requirement):
    """A scopes document of one scope whose lifecycle holds requirement (a Requirement, or a raw requirement row)."""
    if isinstance(requirement, Requirement):
        return {"schemaVersion": SCOPES_SCHEMA_VERSION, "app": APP, "scopes": [scope(lifecycle(requirement)).to_json()], "unscoped": []}
    return {"schemaVersion": SCOPES_SCHEMA_VERSION, "app": APP, "unscoped": [], "scopes": [
        {**scope(lifecycle()).to_json(), "lifecycle": {**lifecycle().to_json(), "requirements": [requirement]}}]}


# id, a requirement's settled part -> the scopes validator's problems
@pytest.mark.parametrize("requirement, problems", [
    pytest.param(replace(OPEN_KEY, settled=Settled("guess", 3)), ["scopes[0] requirement key: settled origin 'guess' is not a closed origin"],
                 id="an-unknown-origin"),
    pytest.param(replace(OPEN_KEY, settled=Settled("field", 3)), ["scopes[0] requirement key: settled origin 'field' is not a closed origin"],
                 id="an-open-origin"),
    pytest.param(replace(OPEN_KEY, settled=Settled("keystore", 99)), ["scopes[0] requirement key: settled cites line 99, not a line of the file"],
                 id="a-line-outside-the-file"),
    pytest.param(Requirement("input", "literal", 9, 12, (), Settled("literal", 3)),
                 ["scopes[0] requirement input: settled over the closed origin 'literal'"], id="over-a-closed-origin"),
    pytest.param(SETTLED_ROW, ["scopes[0] requirement key: settled is not {origin, line}"], id="another-shape"),
])
def test_the_scopes_validator_refuses(requirement, problems):
    assert validate_scopes(scopes_doc(requirement), {FILE: 40}) == problems


def test_a_public_key_from_an_app_wrapper_is_the_wrappers_not_a_key_stores():
    text = ("class Fp { Store store;\n void f() {\n byte[] k = this.store.getPublicKey();\n"
            " MessageDigest md = MessageDigest.getInstance(\"H\");\n md.update(k);\n md.digest();\n }\n}\n")
    s = {"file": "Fp.java", "line": 4, "call": 'MessageDigest.getInstance("H")', "engineType": "MessageDigest",
         "resolvedAlgorithm": None, "resolvedProvider": None, "resolution": "resolved"}
    lc = read_site(parse(text, of_file("Fp.java")), s, read_engines())
    assert lc.lifecycle.origin_of("input").origin == "field"
