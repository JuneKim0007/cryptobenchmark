import pytest

from perfrepair.dto.lifecycle import Lifecycle
from perfrepair.scope.engines import read_engines
from perfrepair.source.language import of_file
from testkit.parser_reader import LIFECYCLE, read

pytest.importorskip("tree_sitter")
pytest.importorskip("tree_sitter_java")
pytest.importorskip("tree_sitter_kotlin")

from perfrepair.scope.lifecycle.read import read_site  # noqa: E402
from perfrepair.scope.syntax.parser import parse  # noqa: E402

F = LIFECYCLE


def steps(lc: Lifecycle) -> list[tuple]:
    return [(s.role, s.call, s.where) for s in lc.steps]


@pytest.mark.parametrize("file, marker, status, reasons, binding", [
    ("Box.java", "local", "bounded", (), "local"),
    ("Box.java", "chain", "bounded", (), "chain"),
    ("Box.java", "returned", "partially_bounded", ("escape", "depth1"), "returned"),
    ("Box.java", "field", "partially_bounded", ("field", "depth1"), "field"),
    ("Box.java", "wrapper", "partially_bounded", ("wrapper",), "local"),
    ("Box.java", "no_real_use", "no_real_use", (), "discarded"),
    ("Box.java", "argument", "partially_bounded", ("escape", "depth1"), "argument"),
    ("Seal.kt", "lazy_field", "partially_bounded", ("field", "depth1"), "field"),
    ("Seal.kt", "apply", "bounded", (), "local"),
    ("Seal.kt", "chain", "bounded", (), "chain"),
    ("Seal.kt", "with", "bounded", (), "chain"),
    ("Seal.kt", "deferred", "partially_bounded", ("deferred",), "local"),
    ("Seal.kt", "no_real_use", "no_real_use", (), "local"),
    ("Seal.kt", "engine_unknown", "unsupported", ("engine_unknown",), None),
])
def test_status_reasons_and_binding(file, marker, status, reasons, binding):
    lc = read(file, marker)
    assert (lc.status, lc.reasons, lc.binding) == (status, reasons, binding)


INIT, FINAL = ("configure", "init", "same"), ("use", "doFinal", "same")


# id, a marked site -> its steps (role, call, where), requirements (name, origin, line, at) and operations, from the engine table
@pytest.mark.parametrize("file, marker, reading", [
    pytest.param("Box.java", "local", ([INIT, FINAL], [("key", "parameter", 10, 12), ("input", "parameter", 10, 13)], ("DECRYPT",)),
                 id="local"),
    pytest.param("Box.java", "field", ([INIT, ("use", "doFinal", "depth1")], [("key", "parameter", 29, 31), ("input", "parameter", 34, 35)],
                                       ("ENCRYPT",)), id="a-field-is-followed-into-its-other-methods-one-away"),
    pytest.param("Box.java", "returned", ([("configure", "init", "depth1"), ("use", "doFinal", "depth1")],
                                          [("key", "literal", 25, 25), ("input", "parameter", 24, 26)], ("COMPUTE_MAC",)),
                 id="a-helper-return-is-followed-to-its-same-class-caller"),
    pytest.param("Box.java", "wrapper", ([INIT, ("consume", "CipherOutputStream", "same")], [("key", "parameter", 38, 40)], ("ENCRYPT",)),
                 id="a-known-consumer-is-a-use"),
    pytest.param("Box.java", "argument", ([("use", "digest", "depth1")], [("input", "parameter", 55, 56)], ("DIGEST",)),
                 id="a-callee-is-read-one-away"),
    pytest.param("Seal.kt", "apply", ([INIT, FINAL], [("key", "field", 4, 8), ("input", "parameter", 7, 9)], ("DECRYPT",)),
                 id="kotlin-apply-acts-on-the-object"),
    pytest.param("Seal.kt", "with", ([("use", "digest", "same")], [("input", "parameter", 16, 16)], ("DIGEST",)),
                 id="kotlin-with-acts-on-the-object"),
])
def test_reading(file, marker, reading):
    lc = read(file, marker)
    assert (steps(lc), [(r.name, r.origin, r.line, r.at) for r in lc.requirements], lc.operations) == reading


def test_an_unread_call_is_unsupported_with_its_reason():
    text = (F / "Seal.kt").read_text()
    lc = read_site(parse(text, of_file("Seal.kt")), {"line": 1, "call": "Cipher.getInstance(\"Z\")",
                                                     "engineType": "Cipher"}, read_engines()).lifecycle
    assert (lc.status, lc.reasons) == ("unsupported", ("call_not_found",))


def test_a_value_reassigned_from_itself_reads_back_to_its_first_definition():
    text = "class A {\n  Object f(java.io.InputStream in) throws Exception {\n    KeyFactory k = KeyFactory.getInstance(\"X\");\n" \
           "    byte[] e = Store.readText(in).getBytes();\n    e = Codec.decode(e);\n" \
           "    return k.generatePrivate(new PKCS8EncodedKeySpec(e));\n  }\n}\n"
    site = {"line": 3, "call": "KeyFactory.getInstance(\"X\")", "engineType": "KeyFactory"}
    lc = read_site(parse(text, of_file("A.java")), site, read_engines()).lifecycle
    assert [(r.name, r.origin, r.line) for r in lc.requirements] == [("input", "storage", 4)]


def _compared(text: str, file: str = "A.java") -> bool:
    line = next(n for n, t in enumerate(text.splitlines(), 1) if "getInstance" in t)
    site = {"line": line, "call": 'MessageDigest.getInstance("X")', "engineType": "MessageDigest"}
    return read_site(parse(text, of_file(file)), site, read_engines()).lifecycle.outputCompared


def _java(body: str) -> str:
    return f'class A {{\n  boolean f(byte[] a, byte[] b, byte[] kept) throws Exception {{\n    MessageDigest m = MessageDigest.getInstance("X");\n{body}\n  }}\n}}\n'


KOTLIN_HEAD = 'class A {\n  fun f(a: ByteArray, b: ByteArray, kept: ByteArray): Boolean {\n    val m = MessageDigest.getInstance("X")\n'


# id, a function digesting with m -> whether m's output is compared only with its own outputs in the function
@pytest.mark.parametrize("text, file, compared", [
    pytest.param(_java("    byte[] x = m.digest(a);\n    byte[] y = m.digest(b);\n    return Arrays.equals(x, y);"), "A.java", True,
                 id="two-digests-compared"),
    pytest.param(_java("    return MessageDigest.isEqual(m.digest(a), m.digest(b));"), "A.java", True, id="is-equal"),
    pytest.param(_java("    byte[] x = m.digest(a);\n    return x.equals(m.digest(b));"), "A.java", True, id="equals-on-one-digest"),
    # a reference from elsewhere was made by the current algorithm: the swap breaks it
    pytest.param(_java("    return Arrays.equals(m.digest(a), kept);"), "A.java", False, id="a-kept-reference"),
    pytest.param(_java("    byte[] x = m.digest(a);\n    return Arrays.equals(x, this.kept);"), "A.java", False, id="a-field-reference"),
    pytest.param(_java("    byte[] x = m.digest(a);\n    byte[] y = m.digest(b);\n    this.kept = y;\n    return Arrays.equals(x, y);"),
                 "A.java", False, id="an-output-kept-in-a-field"),
    pytest.param(_java("    byte[] x = m.digest(a);\n    byte[] y = m.digest(b);\n    log(y[0]);\n    return Arrays.equals(x, y);"),
                 "A.java", False, id="an-output-used-elsewhere"),
    pytest.param(_java("    byte[] x = m.digest(a);\n    byte[] y = m.digest(b);\n    return Arrays.equals(x, y) || y.length > 0;"),
                 "A.java", False, id="a-comparison-not-alone"),
    pytest.param(_java("    return m.digest(a);"), "A.java", False, id="no-comparison"),
    pytest.param(_java("    pass(m);\n    return Arrays.equals(m.digest(a), m.digest(b));"), "A.java", False, id="handed-to-a-call"),
    pytest.param(KOTLIN_HEAD + "    val x = m.digest(a)\n    val y = m.digest(b)\n    return x.contentEquals(y)\n  }\n}\n", "A.kt",
                 True, id="kotlin-content-equals"),
    pytest.param(KOTLIN_HEAD + "    val x = m.digest(a)\n    return x.contentEquals(kept)\n  }\n}\n", "A.kt", False,
                 id="kotlin-a-kept-reference"),
])
def test_output_compared(text, file, compared):
    assert _compared(text, file) is compared
