import pytest

from perfrepair.dto.site import Scope
from perfrepair.repair.operation import has_operation
from perfrepair.source import language
from perfrepair.source.code import Code

CALL = 'MessageDigest.getInstance("MD5")'
KOTLIN_RUN = "fun f(b: ByteArray): ByteArray =\n  MessageDigest.getInstance(\"MD5\").run {\n    reset()\n    digest(b)\n  }\n"


def check(body: str, lang) -> bool:
    text = "class A {\n" + body + "}\n"
    lines = text.splitlines()
    line = next(i for i, l in enumerate(lines, 1) if "getInstance(" in l)
    scope = Scope("0" * 12, "demo", "A.java", line, CALL, "f", 2, len(lines) - 1, "MessageDigest", "MD5", None, "default")
    return has_operation(Code.of(text, lang), scope)


# id, a function around the call, its language -> whether it operates on the primitive (creating or configuring is no operation)
@pytest.mark.parametrize("body, lang, operates", [
    pytest.param("MessageDigest f() throws Exception {\n  return MessageDigest.getInstance(\"MD5\");\n}\n", language.JAVA, False,
                 id="returned"),
    pytest.param("MessageDigest f() throws Exception {\n  MessageDigest md = MessageDigest.getInstance(\"MD5\");\n  md.reset();\n"
                 "  return md;\n}\n", language.JAVA, False, id="setup_only"),
    pytest.param("void f() {\n  try {\n    MessageDigest md = MessageDigest.getInstance(\"MD5\");\n  } catch (Exception e) {\n"
                 "    log(e);\n  }\n}\n", language.JAVA, False, id="dead_local"),
    pytest.param("void f() throws Exception {\n  hmac = MessageDigest.getInstance(\"MD5\");\n  hmac.reset();\n}\n", language.JAVA, False,
                 id="field_setup_only"),
    pytest.param("byte[] f(byte[] in) throws Exception {\n  MessageDigest md = MessageDigest.getInstance(\"MD5\");\n  md.reset();\n"
                 "  return md.digest(in);\n}\n", language.JAVA, True, id="local_op"),
    pytest.param("byte[] f(byte[] in) throws Exception {\n  return MessageDigest.getInstance(\"MD5\").digest(in);\n}\n", language.JAVA,
                 True, id="chained"),
    pytest.param("byte[] f(byte[] in) throws Exception {\n  MessageDigest md = MessageDigest.getInstance(\"MD5\");\n"
                 "  return run(md, in);\n}\n", language.JAVA, True, id="handed_to_call"),
    pytest.param("void f() throws Exception {\n  md = MessageDigest.getInstance(\"MD5\");\n  compute();\n}\n", language.JAVA, True,
                 id="field_then_own_method"),
    pytest.param("byte[] f(int k, byte[] in) throws Exception {\n  MessageDigest d;\n  switch (k) {\n  case 1:\n"
                 "    d = MessageDigest.getInstance(\"MD5\");\n    break;\n  default:\n    throw new IllegalStateException();\n  }\n"
                 "  return d.digest(in);\n}\n", language.JAVA, True, id="case_label_above"),
    pytest.param(KOTLIN_RUN, language.KOTLIN, True, id="kotlin-scope-block-top-level-call"),
    pytest.param(KOTLIN_RUN.replace("    digest(b)\n", ""), language.KOTLIN, False, id="kotlin-scope-block-setup-only"),
])
def test_has_operation(body, lang, operates):
    assert check(body, lang) is operates
