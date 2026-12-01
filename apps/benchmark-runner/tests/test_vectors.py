"""Known answers: the packaged vectors are whole, what stops a run, what is only reported, and how one vector fills per provider."""
import pathlib

import pytest
import yaml

from cryptobench.stages.verification import vectors
from cryptobench.shared.errors.input_error import InputError
from testkit.files import yaml_file

FIXTURE = pathlib.Path(__file__).resolve().parents[2] / "benchmark/modules/benchmark/src/test/resources/known-answers-fixture.yaml"
VECTOR = {"id": "mine", "source": "s", "type": "Cipher", "algorithm": "ChaCha20", "operations": ["ENCRYPT"], "input": "00", "output": "00"}
SHA256 = {"id": "mine-sha256", "source": "s", "type": "MessageDigest", "algorithm": "SHA256", "operations": ["DIGEST"], "input": "616263",
          "output": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}
ECB = {"id": "mine-ecb", "source": "s", "type": "Cipher", "algorithm": "AES/ECB/NoPadding", "operations": ["ENCRYPT", "DECRYPT"],
       "key": {"algorithm": "AES", "secret": "2b7e151628aed2a6abf7158809cf4f3c"}, "input": "6bc1bee22e409f96e93d7e117393172a", "output": "3ad77bb40d7a3660a89ecaf32466ef97"}
SIGN = {**ECB, "id": "mine-sign", "key": {"algorithm": "AES", "secret": "00" * 32}, "operations": ["SIGN"]}
ECDSA = {"id": "mine-ecdsa", "source": "s", "type": "Signature", "algorithm": "SHA256withECDSA", "operations": ["SIGN", "VERIFY"], "input": "00", "output": "00"}
ORPHAN = "orphan_vector: {} matches no case of this run by type, name or alias, operation and key size"


def folder(t, *entries, name="cipher.secret.yaml"):
    yaml_file(t / name, {"schemaVersion": 1, "vectors": list(entries)})
    return t


def user_fill(effective, *entries, name):
    def fill(t):
        document, warnings = vectors.filled(effective, "jdk-25", folder(t, *entries, name=name))
        return [(v["id"], v["provider"], v["algorithm"]) for v in document["vectors"] if v["origin"] == "user"], warnings
    return fill


def fills(platform, provider, vector, key):
    effective = {"providers": {provider: {"Cipher": {"ChaCha20": {}}}}}
    return lambda _t: {v["id"]: v for v in vectors.filled(effective, platform)[0]["vectors"]}[vector][key]


def ecb_sizes(*sizes):
    return {"providers": {"SunJCE": {"Cipher": {"AES/ECB/NOPADDING": {"keySizes": list(sizes)}}}}}


# id, the call on a tmp folder, its value or the refusal's code (an InputError's message start)
ROWS = [
    ("packaged-guide-ids-exist", lambda _t: vectors.checked(vectors.load()), []),
    ("missing-folder", lambda t: vectors.load(t / "typo"), InputError("vectors_folder_missing")),
    ("duplicate-id", lambda t: vectors.load(folder(t, {**VECTOR, "id": "sha1-abc"})), InputError("duplicate_id")),
    ("unknown-field", lambda t: vectors.load(folder(t, {**VECTOR, "nonse": "00"})), InputError("unknown fields")),
    ("no-family", lambda t: vectors.load(folder(t, VECTOR, name="made.up.yaml")), InputError("no family")),
    ("no-entry-no-warning", lambda t: vectors.checked(vectors.load(folder(t, VECTOR))), []),
    ("name-or-alias-match", user_fill({"providers": {"SUN": {"MessageDigest": {"SHA-256": {}}}}}, SHA256, name="digest.none.yaml"),
     ([("mine-sha256", "SUN", "SHA-256")], [])),
    ("orphan-size-or-op", user_fill(ecb_sizes(256), ECB, SIGN, name="cipher.secret.yaml"), ([], [ORPHAN.format("mine-ecb"), ORPHAN.format("mine-sign")])),
    ("size-match", user_fill(ecb_sizes(128, 256), ECB, name="cipher.secret.yaml"), ([("mine-ecb", "SunJCE", "AES/ECB/NOPADDING")], [])),
    ("counter0-runs", fills("android-36", "AndroidOpenSSL", "chacha20-rfc8439-a2-1", "parameters"),
     {"class": "javax.crypto.spec.IvParameterSpec", "arguments": [{"hex": "00" * 12}]}),
    ("counter0-other-unexpressible", lambda t: "fixes it at 0" in fills("android-36", "AndroidOpenSSL", "chacha20-rfc8439-2.4.2", "unexpressible")(t), True),
    ("counter1-runs", fills("jdk-25", "SunJCE", "chacha20-rfc8439-2.4.2", "parameters"),
     {"class": "javax.crypto.spec.ChaCha20ParameterSpec", "arguments": [{"hex": "000000000000004a00000000"}, 1]}),
    ("counter1-other-unexpressible", lambda t: "fixes it at 1" in fills("jdk-25", "SunJCE", "chacha20-rfc8439-a2-1", "unexpressible")(t), True),
    ("no-compared", lambda _t: vectors.coverage([{"case": {"type": "MessageDigest", "algorithm": "MD5"},
                                                  "oracles": {"knownAnswer": {"verdict": "not_checkable", "reason": "no_vector: x"}}}])[1], False),
    ("randomized-sign-stops", user_fill({"providers": {"SunEC": {"Signature": {"SHA256withECDSA": {}}}}}, ECDSA, name="signature.pair.yaml"),
     InputError("vector_on_randomized_operation: mine-ecdsa")),
]


@pytest.mark.parametrize("call, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_vectors(tmp_path, call, expected):
    if isinstance(expected, InputError):
        with pytest.raises(InputError, match=str(expected)):
            call(tmp_path)
    else:
        assert call(tmp_path) == expected


def test_the_kotlin_fixture_keeps_the_published_answers():
    packaged, fixture = vectors.load(), yaml.safe_load(FIXTURE.read_text())["vectors"]
    assert [(v["input"], v["output"], v.get("key")) for v in fixture] == [
        (packaged[v["id"]]["input"], packaged[v["id"]]["output"], packaged[v["id"]].get("key")) for v in fixture]
