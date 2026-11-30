import pytest

from perfrepair.repair.dependencies import dependencies, load, tokens
from perfrepair.source import language


def test_a_numeric_literal_is_one_token():
    assert tokens("x & 0xff | 0b1010 + 10L * 1.5e-3f + 0..n") == \
        ["x", "&", "0xff", "|", "0b1010", "+", "10L", "*", "1.5e-3f", "+", "0", ".", ".", "n"]


# id, a Java function -> the names it needs imported
@pytest.mark.parametrize("function, needed", [
    pytest.param("int f(int x) {\n  return x & 0xFF;\n}\n", [], id="a-hex-literal-is-no-name"),
    pytest.param("void f() {\n  StringBuffer s = new StringBuffer();\n  throw new AssertionError(s);\n}\n", [], id="java-lang"),
])
def test_dependencies(function, needed):
    assert dependencies(function, language.JAVA, [], load("java")) == needed
