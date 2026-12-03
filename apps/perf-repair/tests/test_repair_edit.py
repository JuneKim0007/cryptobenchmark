"""The edit step: one replacement's provider, algorithm or pins written into a copy of its call, or rejected with a reason; a unit's
members applied together or not at all."""
import pytest

from cryptobench.shared.paths import AppTree
from perfrepair.dto.site import Scope, scope_id
from perfrepair.dto.unit import Unit, unit_id

from perfrepair.repair.edit import edit_app
from perfrepair.repair.edit.specs import load
from perfrepair.validation.repair import validate_edits
from repair_fixture import APP, JAVA, KOTLIN, ROOT, algorithm, digests, pins, provider, replace, scope

LITERAL = scope(JAVA, "byte[] literal(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding", "Slow")')
ABSENT = scope(JAVA, "byte[] absent(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding")')
LOOKED_UP = scope(JAVA, "byte[] lookedUp(byte[] in)", 'Cipher.getInstance(ALG, Security.getProvider("Slow"))')
MULTI = scope(JAVA, "byte[] multiLine(byte[] in, byte[] iv)", 'Cipher.getInstance("AES/GCM/NoPadding", "Slow")')
NESTED = scope(JAVA, "byte[] nested(byte[] in)", 'Cipher.getInstance(name(prefix("AES"), "GCM"), "Slow")')
TWICE = scope(JAVA, "byte[] twice(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding")')
WRAP = scope(KOTLIN, "fun wrap(", 'Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding")')
UNWRAP = scope(KOTLIN, "fun unwrap(", 'Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding", "Slow")')
TEMPLATE = scope(KOTLIN, "fun template(", 'Cipher.getInstance("AES/$mode/NoPadding", "Slow")')
ALL = [LITERAL, ABSENT, LOOKED_UP, MULTI, NESTED, TWICE, WRAP, UNWRAP, TEMPLATE]


def solo(scopes):
    return [Unit(unit_id(APP, [s.id]), (s.id,)) for s in scopes]


def run(tmp_path, *replacements, scopes=ALL, units=None):
    out = AppTree(tmp_path, APP)
    doc = edit_app({s.id: s for s in scopes}, list(replacements), ROOT, out, load(), solo(scopes) if units is None else units)
    assert validate_edits(doc, APP, {s.id for s in scopes}) == []
    return doc, out


def one(tmp_path, s, *edits):
    doc, out = run(tmp_path, replace(s, *edits))
    [row] = doc["edits"]
    patched = out.patched / s.file
    return row, patched.read_text() if patched.exists() else None


def call_line(text, s):
    return text.splitlines()[s.line - 1].strip()


SUNJCE_OAEP256 = {"mode": "ECB", "padding": "OAEPWITHSHA-256ANDMGF1PADDING", "digest": "SHA-256", "mgf1": "SHA-1",
                  "labelBytes": 0, "keyBits": 2048}
# the spec fields of a real results row (Cipher RSA OAEP SHA-256, SunJCE, host JDK25) the OAEP spec pins
TAKEN = {k: v for k, v in SUNJCE_OAEP256.items() if k in load().spec_for({"digest", "mgf1"}).pinnable}


def line(s, offset=0):
    return lambda row, text: text.splitlines()[s.line - 1 + offset].strip()


def holding(text, words):
    """The patched file's lines that hold words, stripped."""
    return [line.strip() for line in text.splitlines() if words in line]


def rejected(row, text):
    return row["status"], row["reason"], row["diff"], text


# id, the scope, its edits, the read of (its edit row, the patched file), its value
EDITS = [
    ("set-provider-rewrites-a-literal-provider", LITERAL, (provider("Fast"),),
     lambda row, text: (row["status"], row["reason"], call_line(text, LITERAL),
                        '+        Cipher c = Cipher.getInstance("AES/GCM/NoPadding", "Fast");' in row["diff"]),
     ("applied", None, 'Cipher c = Cipher.getInstance("AES/GCM/NoPadding", "Fast");', True)),
    ("set-provider-appends-an-absent-provider", ABSENT, (provider("Fast"),), line(ABSENT),
     'Cipher c = Cipher.getInstance("AES/GCM/NoPadding", "Fast");'),
    ("set-provider-rewrites-the-name-inside-get-provider", LOOKED_UP, (provider("Fast"),), line(LOOKED_UP),
     'Cipher c = Cipher.getInstance(ALG, Security.getProvider("Fast"));'),
    ("set-provider-spans-a-multi-line-call-with-a-comment-and-keeps-line-numbers", MULTI, (provider("Fast"),),
     lambda row, text: (text.count("\n") - (ROOT / JAVA).read_text().count("\n"), text.splitlines()[MULTI.line + 1].strip(),
                        text.splitlines()[MULTI.line].strip()), (0, '"Fast");', '"AES/GCM/NoPadding", // the app\'s choice')),
    ("set-provider-finds-the-closing-paren-past-nested-calls", NESTED, (provider("Fast"),), line(NESTED),
     'Cipher c = Cipher.getInstance(name(prefix("AES"), "GCM"), "Fast");'),
    ("set-provider-in-kotlin-escapes-a-dollar", UNWRAP, (provider("Fa$t"),), line(UNWRAP),
     'val c = Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding", "Fa\\$t").apply {'),
    ("set-algorithm-rewrites-a-literal-in-a-multi-line-kotlin-call", TEMPLATE, (algorithm("AES/GCM/NoPadding"),),
     lambda row, text: (row["status"], text.splitlines()[TEMPLATE.line].strip()), ("applied", '"AES/GCM/NoPadding",')),
    ("set-algorithm-with-provider-on-one-call", LITERAL, (algorithm("AES/CBC/PKCS5Padding"), provider("Fast")), line(LITERAL),
     'Cipher c = Cipher.getInstance("AES/CBC/PKCS5Padding", "Fast");'),
    ("pin-parameters-appends-a-rendered-spec-to-the-kotlin-init", WRAP, (pins(digest="SHA-256", mgf1="SHA-1"),), line(WRAP, 1),
     'c.init(Cipher.ENCRYPT_MODE, key, javax.crypto.spec.OAEPParameterSpec("SHA-256", "MGF1", '
     'java.security.spec.MGF1ParameterSpec("SHA-1"), javax.crypto.spec.PSource.PSpecified.DEFAULT))'),
    ("pin-parameters-takes-the-spec-fields-of-a-real-results-row", WRAP, (pins(**TAKEN),),
     lambda row, text: (TAKEN, row["status"], holding(text, "OAEPParameterSpec(")), ({"digest": "SHA-256", "mgf1": "SHA-1"}, "applied", [
         'c.init(Cipher.ENCRYPT_MODE, key, javax.crypto.spec.OAEPParameterSpec("SHA-256", "MGF1", java.security.spec.MGF1ParameterSpec("SHA-1"), '
         'javax.crypto.spec.PSource.PSpecified.DEFAULT))'])),
    ("pin-parameters-finds-a-bare-init-in-an-apply-block", UNWRAP, (pins(digest="SHA-256", mgf1="SHA-256"),),
     lambda row, text: text.splitlines()[UNWRAP.line].strip(),
     'init(Cipher.DECRYPT_MODE, key, javax.crypto.spec.OAEPParameterSpec("SHA-256", "MGF1", java.security.spec.MGF1ParameterSpec("SHA-256"), '
     'javax.crypto.spec.PSource.PSpecified.DEFAULT))'),
    ("pin-parameters-overrides-only-pinned-fields-of-an-existing-spec", MULTI, (pins(tagBits=128),),
     lambda row, text: holding(text, "GCMParameterSpec("), ["c.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, iv));"]),
    ("pin-parameters-renders-a-fresh-iv-when-encrypting", ABSENT, (pins(tagBits=128, ivBytes=12),),
     lambda row, text: holding(text, "GCMParameterSpec("), [
         "c.init(Cipher.ENCRYPT_MODE, this.key, new javax.crypto.spec.GCMParameterSpec(128, ((java.util.function.Supplier<byte[]>) () -> "
         "{ byte[] pinnedIvBytes = new byte[12]; new java.security.SecureRandom().nextBytes(pinnedIvBytes); return pinnedIvBytes; }).get()));",
         "c.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(96, iv));"]),
    ("never-a-fresh-iv-when-decrypting", MULTI, (pins(tagBits=128, ivBytes=12),), rejected, ("rejected", "unsupported_expression", "", None)),
    ("set-algorithm-never-edits-a-constant", LOOKED_UP, (algorithm("AES/CBC/PKCS5Padding"),), rejected, ("rejected", "algorithm_not_literal", "", None)),
    ("an-ambiguous-init", TWICE, (pins(tagBits=128),), rejected, ("rejected", "ambiguous_init", "", None)),
    ("unknown-parameters", WRAP, (pins(colour="red"),), rejected, ("rejected", "unknown_parameters", "", None)),
    ("a-missing-pin", WRAP, (pins(),), rejected, ("rejected", "missing_parameter", "", None)),
    ("the-same-provider-is-no-change", LITERAL, (provider("Slow"),), rejected, ("rejected", "no_change", "", None)),
    ("no-provider-is-a-missing-parameter", LITERAL, (provider(None),), rejected, ("rejected", "missing_parameter", "", None)),
]


@pytest.mark.parametrize("s, edits, read, value", [pytest.param(*row[1:], id=row[0]) for row in EDITS])
def test_edit(tmp_path, s, edits, read, value):
    assert read(*one(tmp_path, s, *edits)) == value


def together(*scopes):
    ids = [s.id for s in scopes]
    return [Unit(unit_id(APP, ids), tuple(ids))] + solo([s for s in ALL if s not in scopes])


MOVED = scope(JAVA, "byte[] literal(byte[] in)", LITERAL.call, line_shift=1)
CHANGED = scope(JAVA, "byte[] literal(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding", "Other")')
SAME = scope(JAVA, "byte[] literal(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding", "Slow")')
TWIN = Scope(scope_id(APP, SAME.file, "other", SAME.line, SAME.call), APP, SAME.file, SAME.line, SAME.call, "other", SAME.start,
             SAME.end, SAME.engineType, SAME.algorithm, SAME.provider, SAME.resolution)


def statuses(doc, out):
    return {e["scope"]: e["status"] for e in doc["edits"]}


def patched_ends(doc, out, *scopes):
    text = (out.patched / JAVA).read_text()
    return [call_line(text, s).endswith('"Fast");') for s in scopes]


def blocked(doc, out):
    rows = {e["scope"]: e for e in doc["edits"]}
    text = (out.patched / LITERAL.file).read_text()
    return (rows[TEMPLATE.id]["status"], "blockedBy" in rows[TEMPLATE.id], rows[LITERAL.id],
            'getInstance("AES/GCM/NoPadding", "Slow")' in call_line(text, LITERAL), rows[ABSENT.id]["status"], call_line(text, ABSENT).endswith('"Fast");'),
            rows[TEMPLATE.id]["reason"])


# id, the replacements, the scopes (None: all), the units (None: one per scope), the read of (edits.json, the app tree), its value
RUNS = [
    ("rejected-scopes-leave-no-copy-and-applied-ones-share-their-file",
     (replace(LITERAL, provider("Fast")), replace(ABSENT, provider("Fast")), replace(TWICE, pins(tagBits=128))), None, None,
     lambda doc, out: (statuses(doc, out), (out.patched / JAVA).read_text().count('"Fast"'), (out.original / JAVA).read_bytes() == (ROOT / JAVA).read_bytes(),
                       (out.patched / KOTLIN).exists()),
     ({LITERAL.id: "applied", ABSENT.id: "applied", TWICE.id: "rejected"}, 2, True, False)),
    ("keep-decisions-are-not-listed", (type(replace(LITERAL, provider("Fast")))(LITERAL, "keep", None, (), (), "slower"),), None, None,
     lambda doc, out: doc["edits"], []),
    ("a-call-that-moved-is-rejected", (replace(MOVED, provider("Fast")),), [MOVED], None, lambda doc, out: [e["reason"] for e in doc["edits"]], ["call_moved"]),
    ("a-call-that-changed-is-rejected", (replace(CHANGED, provider("Fast")),), [CHANGED], None, lambda doc, out: [e["reason"] for e in doc["edits"]],
     ["call_moved"]),
    ("a-unit-applies-every-member", (replace(LITERAL, provider("Fast")), replace(ABSENT, provider("Fast"))), None, together(LITERAL, ABSENT),
     lambda doc, out: (set(statuses(doc, out).values()), patched_ends(doc, out, LITERAL, ABSENT)), ({"applied"}, [True, True])),
    ("a-unit-with-a-member-that-stays-applies-the-replaced-one-alone", (replace(LITERAL, provider("Fast")),), None, together(LITERAL, ABSENT),
     lambda doc, out: (statuses(doc, out), patched_ends(doc, out, LITERAL, ABSENT)), ({LITERAL.id: "applied"}, [True, False])),
    ("one-rejected-member-rejects-its-unit-and-the-rows-say-why",
     (replace(LITERAL, provider("Fast")), replace(TEMPLATE), replace(ABSENT, provider("Fast"))), None, together(LITERAL, TEMPLATE), blocked,
     ("rejected", False, {"scope": LITERAL.id, "status": "rejected", "reason": "unit_member_rejected", "diff": "",
                          "blockedBy": f"{TEMPLATE.id}: no_edits"}, True, "applied", True, "no_edits")),
    ("two-members-with-overlapping-edits-reject-the-unit", (replace(SAME, provider("Fast")), replace(TWIN, provider("Faster"))), [SAME, TWIN],
     [Unit(unit_id(APP, [SAME.id, TWIN.id]), (SAME.id, TWIN.id))],
     lambda doc, out: ({e["status"] for e in doc["edits"]}, {e["reason"] for e in doc["edits"]}),
     ({"rejected"}, {"overlapping_edits", "unit_member_rejected"})),
]


@pytest.mark.parametrize("replacements, scopes, units, read, value", [pytest.param(*row[1:], id=row[0]) for row in RUNS])
def test_run(tmp_path, replacements, scopes, units, read, value):
    assert read(*run(tmp_path, *replacements, scopes=scopes or ALL, units=units)) == value


# id, the replacements, the scopes, the units, the refusal
REFUSED = [
    ("a-replacement-for-an-unknown-scope-is-an-input-error", [ABSENT], None, "missing from scopes.json"),
    ("a-replacement-outside-every-unit-is-an-input-error", ALL, [], "in no unit"),
]


@pytest.mark.parametrize("scopes, units, refusal", [pytest.param(*row[1:], id=row[0]) for row in REFUSED])
def test_refused(tmp_path, scopes, units, refusal):
    with pytest.raises(ValueError, match=refusal):
        run(tmp_path, replace(LITERAL, provider("Fast")), scopes=scopes, units=units)


def test_editing_is_deterministic_and_never_touches_the_app(tmp_path):
    before = digests()
    replacements = [replace(s, provider("Fast")) for s in ALL]
    first, out = run(tmp_path / "a", *replacements)
    second, again = run(tmp_path / "b", *reversed(replacements))
    assert first == second
    assert digests(out.patched) == digests(again.patched)
    assert digests() == before


def _own_app(tmp_path, file, text, function, call):
    root = tmp_path / "app"
    (root / file).parent.mkdir(parents=True)
    (root / file).write_text(text)
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines, 1) if function in l)
    end = next(i for i in range(start, len(lines) + 1) if lines[i - 1] == "    }")
    line = next(i for i in range(start, end + 1) if "getInstance(" in lines[i - 1])
    s = Scope(scope_id(APP, file, function, line, call), APP, file, line, call, function, start, end,
              "Cipher", None, None, "default")
    doc = edit_app({s.id: s}, [replace(s, provider("Fast"))], root, AppTree(tmp_path / "run", APP), load(), solo([s]))
    return doc["edits"][0]


@pytest.mark.parametrize("file, text", [
    # a nested Kotlin comment: the old edit lexer ended it at the first */ and saw an unbalanced {
    ("src/A.kt", 'object A {\n    fun f(): Cipher {\n        /* old /* inner */ { */\n'
                 '        return Cipher.getInstance("AES/GCM/NoPadding")\n    }\n}\n'),
    # Java has no string templates: the old edit lexer read "${" as one and swallowed the call
    ("src/A.java", 'class A {\n    Cipher f() throws Exception {\n        String t = "${";\n'
                   '        return Cipher.getInstance("AES/GCM/NoPadding");\n    }\n}\n'),
])
def test_edit_lexes_like_the_scope_step(tmp_path, file, text):
    row = _own_app(tmp_path, file, text, "f()", 'Cipher.getInstance("AES/GCM/NoPadding")')
    assert (row["status"], row["reason"]) == ("applied", None)
    assert '+        return Cipher.getInstance("AES/GCM/NoPadding", "Fast")' in row["diff"]


@pytest.mark.parametrize("extra", [{"reason": "unit_member_rejected"}, {"reason": "no_change", "blockedBy": "x"}],
                         ids=["a-member-rejection-without-its-blocker", "a-blocker-on-another-reason"])
def test_the_validator_wants_blocked_by_exactly_with_its_reason(extra):
    edit = {"scope": LITERAL.id, "status": "rejected", "diff": "", **extra}
    assert validate_edits({"schemaVersion": 1, "app": APP, "edits": [edit]}, APP, {LITERAL.id})
