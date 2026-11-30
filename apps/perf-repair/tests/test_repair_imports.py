import pytest

from perfrepair.repair.dependencies import dependencies, load
from perfrepair.repair.imports import used_imports
from perfrepair.source import language

JAVA = ["import java.util.Arrays;", "import javax.crypto.Cipher;", "import static a.b.Hex.encode;", "import a.b.Unused;",
        "import c.d.*;", "import androidx.annotation.NonNull;"]
KOTLIN = ["import a.b.Hex as H", "import a.b.toHex", "import a.b.getValue", "import a.b.Unused"]


def pruned(function, imports, lang):
    names = load(lang.name)
    deps = dependencies(function, lang, imports, names)
    return used_imports(imports, [function], lang, names, deps)


# id, the function, the file's imports and language -> the imports kept
@pytest.mark.parametrize("function, imports, lang, kept", [
    pytest.param("@NonNull byte[] f(byte[] in) throws Exception {\n  return encode(Cipher.getInstance(\"AES\").doFinal(in));\n}\n",
                 JAVA, language.JAVA, ["import javax.crypto.Cipher;", "import static a.b.Hex.encode;"], id="only-used-names"),
    pytest.param("byte[] f(byte[] in) throws Exception {\n  return Helper.go(Arrays.copyOf(in, 1));\n}\n", JAVA, language.JAVA,
                 ["import java.util.Arrays;", "import c.d.*;"], id="wildcard-while-a-name-is-unresolved"),
    pytest.param("fun f(b: ByteArray): String {\n  val k by lazy { b }\n  return H.x(k).toHex()\n}\n", KOTLIN, language.KOTLIN,
                 KOTLIN[:3], id="kotlin-aliases-extensions-operator-conventions"),
])
def test_used_imports(function, imports, lang, kept):
    assert pruned(function, imports, lang) == kept
