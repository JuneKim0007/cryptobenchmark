import json
from pathlib import Path

import pytest

from perfrepair.app.__main__ import main
from perfrepair.scope.extract import enclosing, functions
from perfrepair.dto.lifecycle import Lifecycle, Requirement
from perfrepair.scope.engines import read_engines
from perfrepair.scope.facts import key_source, key_source_view, read_patterns, sinks
from perfrepair.source.language import JAVA, KOTLIN
from perfrepair.source.code import Code
from perfrepair.validation.app import validate_app_facts, validate_scopes
from perfrepair.check.run import validate_run
from perfrepair.screen.catalog import screening_catalog
from testkit.flows.perf_repair.recorded import with_results
from perfrepair.app.facts.path_id import path_id

F = Path(__file__).parent / "fixtures"
MANIFEST = F / "results" / "test-api36-00000000" / "manifest.yaml"
DEMO = path_id(F / "app")


def _fn(text: str, language, needle: str = "getInstance"):
    code = Code.of(text, language)
    fn = enclosing(functions(code), code.text.index(needle))
    return code, fn


def _span(code, fn):
    return fn.name, code.line(fn.start), code.line(fn.end - 1)


@pytest.fixture
def scopes(tmp_path):
    assert main(["--app", str(F / "app"), "--device-results", str(with_results(tmp_path))]) == 0
    return tmp_path, json.loads((tmp_path / DEMO / "scopes.json").read_text())


def found(text, language):
    """The function around the first getInstance: its (name, first line, last line), params and expression flag; and every function's
    name."""
    code = Code.of(text, language)
    fn = enclosing(functions(code), code.text.index("getInstance"))
    return (fn and (_span(code, fn), fn.params, fn.expression)), [f.name for f in functions(code)]


# id, a source and its language -> the enclosing function (None: none) and every function's name
@pytest.mark.parametrize("text, language, function", [
    pytest.param("class A {\n  int x;\n  @Override\n  public byte[] f(byte[] in, int n) throws Exception {\n"
                 "    if (n > 0) { return C.getInstance(\"x\"); }\n    return null;\n  }\n}\n", JAVA,
                 ((("f", 3, 7), ("in", "n"), False), ["f"]), id="java-span-includes-annotations-and-skips-control-blocks"),
    pytest.param("class A {\n void outer() {\n  Runnable r = new Runnable() {\n   public void run() {\n"
                 "    C.getInstance(\"x\");\n   }\n  };\n }\n}\n", JAVA, ((("run", 4, 6), (), False), ["outer", "run"]),
                 id="java-anonymous-class-method-encloses"),
    pytest.param("class A {\n static { C.getInstance(\"x\"); }\n Object f = C.getInstance(\"y\");\n}\n", JAVA, (None, []),
                 id="java-initializer-has-no-function"),
    pytest.param("class A {\n  fun f(b: ByteArray) =\n    C.getInstance(\"x\")\n      .digest(b)\n  fun g() = 1\n}\n", KOTLIN,
                 ((("f", 2, 4), ("b",), True), ["f", "g"]), id="kotlin-expression-body-spans-its-continuation-lines"),
    pytest.param("class A {\n  @Throws(E::class)\n  private suspend fun <T> List<T>.f(): () -> Any {\n"
                 "    val m = { C.getInstance(\"x\") }\n    return m\n  }\n}\n", KOTLIN, ((("f", 2, 6), (), False), ["f"]),
                 id="kotlin-lambda-belongs-to-its-function-and-modifiers-start-it"),
    pytest.param("interface I {\n  fun a(x: Int): Int\n}\nclass A {\n  val c = C.getInstance(\"x\")\n}\n", KOTLIN, (None, []),
                 id="kotlin-property-and-abstract-fun-are-not-functions"),
    pytest.param("class A constructor(x: Int) {\n  constructor() : this(1) {\n    C.getInstance(\"x\")\n  }\n}\n", KOTLIN,
                 ((("constructor", 2, 4), (), False), ["constructor"]), id="kotlin-secondary-constructor-but-not-primary"),
])
def test_enclosing(text, language, function):
    assert found(text, language) == function


@pytest.mark.parametrize("body, language, expected_sinks, expected_key", [
    ("fun f(k: Key) { c.init(1, k); prefs.edit().putString(\"a\", c.doFinal()).apply() }", KOTLIN,
     ("persist",), "parameter"),
    ("void f(Socket s) { c.init(1, new SecretKeySpec(new byte[]{1}, \"A\")); s.getOutputStream().write(x); }",
     JAVA, ("network",), "literal"),
    ("fun f() = KeyGenerator.getInstance(\"A\").generateKey()", KOTLIN, ("return",), "generated"),
    ("void f(char[] p) { SecretKeyFactory.getInstance(\"P\").generateSecret(new PBEKeySpec(p)); }", JAVA,
     ("local",), "derived"),
    ("void f() { this.out = c.doFinal(); }", JAVA, ("unknown",), "unknown"),
    ("void f() { out = c.doFinal(); }", JAVA, ("unknown",), "unknown"),
    ("fun f() { hash = md.digest(x); return }", KOTLIN, ("unknown",), "unknown"),
    ("void f(byte[] a) { byte[] out; out = md.digest(a); a[0] = 1; int n = 0; n += 1; }", JAVA, ("local",), "unknown"),
    ("fun f(): ByteArray { var h: ByteArray; h = md.digest(); return h }", KOTLIN, ("return",), "unknown"),
])
def test_sinks_and_key_sources(body, language, expected_sinks, expected_key):
    code = Code.of(body, language)
    [fn] = functions(code)
    assert sinks(code, fn, read_patterns()) == expected_sinks
    assert key_source(code, fn, read_patterns()) == expected_key


def test_fixture_scopes(scopes):
    _, doc = scopes
    by_line = {(s["file"].rsplit("/", 1)[-1], s["line"]): s for s in doc["scopes"]}
    vault = by_line[("Vault.kt", 22)]
    assert (vault["function"], vault["start"], vault["end"], vault["sinks"], vault["keySource"]) == \
        ("seal", 20, 27, ["persist"], "keystore")
    assert vault["call"] == "Cipher.getInstance(\n            TRANSFORM\n        )"
    digest = by_line[("Vault.kt", 30)]
    assert (digest["function"], digest["start"], digest["end"], digest["sinks"]) == ("digest", 29, 31, ["return"])
    net = by_line[("Net.java", 16)]
    assert (net["sinks"], net["keySource"], net["algorithm"]) == (["network"], "literal", "AES/GCM/NoPadding")
    assert [(u["line"], u["reason"]) for u in doc["unscoped"]] == [(18, "no_enclosing_function")]


def test_scopes_are_byte_identical_across_runs(scopes, tmp_path_factory):
    run, _ = scopes
    again = tmp_path_factory.mktemp("again")
    assert main(["--app", str(F / "app"), "--device-results", str(with_results(again))]) == 0
    for name in ("sites.json", "app.json", "scopes.json"):
        assert (run / DEMO / name).read_bytes() == (again / DEMO / name).read_bytes()


def test_validators_catch_a_tampered_scope_and_app(scopes):
    _, doc = scopes
    assert validate_scopes(doc) == []
    doc["scopes"][0]["line"] += 1000
    doc["scopes"][1]["sinks"] = ["nowhere"]
    problems = validate_scopes(doc)
    assert any("id is not scope_id" in p for p in problems) and any("outside" in p for p in problems)
    assert any("sinks" in p for p in problems)
    assert validate_app_facts({"schemaVersion": 1, "app": "a", "pathId": "a", "root": "r", "projectRoot": ".", "bundled": [{"artifact": 1}],
                               "registers": [], "minSdk": "24", "targetSdk": None}) == [
        "app.json: minSdk is not int or null", "bundled[0]: artifact is not str"]
    assert validate_app_facts({"schemaVersion": 1, "app": "a", "pathId": "a", "root": "r", "bundled": [], "registers": []}) == [
        "app.json: projectRoot is not str"]


def test_validate_run_reads_app_folders(scopes):
    from perfrepair.data_handler.inbound.__main__ import main as inbound
    run, _ = scopes
    assert inbound(["--device-results", str(with_results(run))]) == 0
    result = validate_run(run, screening_catalog(None))
    assert result[f"{DEMO}/scopes.json"] == [] and result[f"{DEMO}/app.json"] == []


GOOD_LIFECYCLE = {"status": "partially_bounded", "reasons": ["field"], "binding": "field",
                  "steps": [{"role": "use", "call": "f", "line": 4, "where": "depth1"}],
                  "requirements": [{"name": "key", "origin": "field", "line": 2, "at": 4, "depth1": ["generated"]}],
                  "operations": ["OP1"], "outputCompared": False}


# id, a change to a good lifecycle of the first scope in a 40-line file -> the problems validate_scopes finds
@pytest.mark.parametrize("change, problems", [
    pytest.param({"status": "done"},
                 ["scopes[0]: lifecycle status 'done' is not one of ('bounded', 'partially_bounded', 'no_real_use', 'unsupported')",
                  "scopes[0]: lifecycle reason 'field' is not one of () for done"], id="status"),
    pytest.param({"status": "bounded"}, ["scopes[0]: lifecycle reason 'field' is not one of () for bounded"], id="reason-for-bounded"),
    pytest.param({"reasons": []}, ["scopes[0]: lifecycle partially_bounded without a reason"], id="partially-bounded-without-a-reason"),
    pytest.param({"binding": "somewhere"},
                 ["scopes[0]: lifecycle binding 'somewhere' is not one of ('chain', 'local', 'field', 'returned', 'argument', 'discarded', "
                  "'other')"], id="binding"),
    pytest.param({"steps": [{"role": "read", "call": "f", "line": 4, "where": "same"}]},
                 ["scopes[0] step: role 'read' is not one of ('configure', 'use', 'consume', 'other')"], id="role"),
    pytest.param({"requirements": [{"name": "key", "origin": "guess", "line": 2, "at": 4, "depth1": []}]},
                 ["scopes[0] requirement: origin 'guess' is not one of ('parameter', 'field', 'same_class_call', 'other_call', "
                  "'generated', 'derived', 'keystore', 'decoded', 'storage', 'literal', 'unknown')"], id="origin"),
    pytest.param({"steps": [{"role": "use", "call": "f", "line": 99, "where": "same"}]},
                 ["scopes[0]: lifecycle cites line 99, not a line of the file"], id="a-line-outside-the-file"),
    pytest.param({}, [], id="good"),
])
def test_lifecycle_refused(scopes, change, problems):
    _, doc = scopes
    s = doc["scopes"][0]
    s.update(lifecycle={**GOOD_LIFECYCLE, **change}, pattern="fixed", patternReason="held_in_field", patternLines=[4])
    assert validate_scopes(doc, {s["file"]: 40}) == problems


def test_scopes_without_a_lifecycle_or_of_the_old_schema_are_refused(scopes):
    _, doc = scopes
    doc["scopes"][0]["lifecycle"] = None
    assert any("no lifecycle" in p for p in validate_scopes(doc))
    assert validate_scopes({**doc, "schemaVersion": 1})[0] == "schemaVersion 1"


def test_the_engine_table_loads_and_a_bad_one_is_refused(tmp_path):
    engines = read_engines()
    assert engines.factory and all(e.terminal for e in engines.engines.values())
    bad = tmp_path / "engines.yaml"
    bad.write_text("schemaVersion: 1\nfactory: make\nengines:\n  E:\n    terminal: [go]\n    requirements: {stop: {0: key}}\n"
                   "    operations: {call: {walk: OP}}\norigins: {guessed: [x]}\nspecs: {}\naccessors: []\ndecoders: []\n")
    with pytest.raises(ValueError) as e:
        read_engines(bad)
    assert all(p in str(e.value) for p in ("requirement call stop", "outside its lifecycle", "origin guessed"))


def lc(origin, depth1=()):
    return Lifecycle("bounded", binding="local", requirements=(Requirement("key", origin, 1, 2, depth1),))


# id, the lifecycle's key requirement and the patterns' key source -> the key source shown
@pytest.mark.parametrize("lifecycle, patterns, shown", [
    pytest.param(lc("keystore"), "unknown", "keystore", id="the-key-origin"),
    pytest.param(lc("field", ("generated",)), "unknown", "generated", id="a-field-shows-its-depth1-origin"),
    pytest.param(lc("parameter", ("keystore",)), "parameter", "keystore", id="a-parameter-shows-its-depth1-origin"),
    pytest.param(lc("other_call"), "derived", "derived", id="another-call-falls-back-to-the-patterns"),
    pytest.param(None, "literal", "literal", id="no-lifecycle-falls-back-to-the-patterns"),
])
def test_key_source_view(lifecycle, patterns, shown):
    assert key_source_view(lifecycle, patterns) == shown
