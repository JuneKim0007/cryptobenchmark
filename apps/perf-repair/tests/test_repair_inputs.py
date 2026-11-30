from pathlib import Path

import pytest

from cryptobench.shared.document.write import write_text
from perfrepair.repair.inputs import configured, read_effective, scope_inputs
from repair_fixture import JAVA, scope

RESULTS = Path(__file__).parent / "fixtures" / "results" / "test-api36-00000000"
A, B = "Cipher|AES/GCM/NoPadding|P", "Cipher|AES/GCM/NoPadding|Q"
EFFECTIVE = {"run": {"inputSizes": [64, 1024, 16384]}, "providers": {
    "P": {"Cipher": {"AES/GCM/NoPadding": {"keySizes": [128, 256]},
                     "AES/GCM/NoPadding@short": {"keySizes": [192], "inputSizes": [32]}}},
    "Q": {"Cipher": {"AES/GCM/NoPadding": {"inputSizes": [64, 1024], "keySizes": [256]},
                     "ChaCha20": {"providerDefaults": ["keySize"]}}}}}
SEAL = scope(JAVA, "byte[] literal(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding", "Slow")')


# id, the item -> the input and key sizes the run configured it at
@pytest.mark.parametrize("item, sizes", [
    pytest.param(A, ({32, 64, 1024, 16384}, {128, 192, 256}), id="an-item-unions-its-groups-and-takes-the-run-sizes-when-it-sets-none"),
    pytest.param(B, ({64, 1024}, {256}), id="an-item-s-own-sizes"),
    pytest.param("Cipher|aes/gcm/NOPADDING|Q", ({64, 1024}, {256}), id="a-name-in-another-case"),
    pytest.param("Cipher|ChaCha20|Q", ({64, 1024, 16384}, set()), id="provider-defaults-set-no-key-size"),
])
def test_configured(item, sizes):
    assert configured(EFFECTIVE, item) == sizes


SHORT_Q = {**EFFECTIVE, "providers": {**EFFECTIVE["providers"], "Q": {"Cipher": {"AES/GCM/NoPadding": {"inputSizes": [48]}}}}}
APP_SIZED = scope(JAVA, "byte[] literal(byte[] in)", 'Cipher.getInstance("AES/GCM/NoPadding", "Slow")', inputSize=48)


# id, the scope, the two items, the run -> the scope's inputs, or the refusal
@pytest.mark.parametrize("site, items, effective, inputs", [
    pytest.param(SEAL, (A, B), EFFECTIVE, {"inputSize": 1024, "keySize": 256, "from": "run"},
                 id="run-inputs-are-the-largest-sizes-both-items-were-configured-at"),
    pytest.param(SEAL, (A, B), SHORT_Q, {"inputSize": None, "keySize": None, "from": "run"}, id="no-common-size-stays-null-and-is-never-guessed"),
    pytest.param(APP_SIZED, (A, B), EFFECTIVE, {"inputSize": 48, "keySize": None, "from": "app"}, id="the-app-s-static-size-wins-over-the-run"),
    pytest.param(SEAL, (A, "Cipher|AES/GCM/NoPadding|R"), EFFECTIVE,
                 "item_not_configured: Cipher|AES/GCM/NoPadding|R has no providers.R.Cipher.AES/GCM/NoPadding entry in effective.yaml; the results are "
                 "not the run the groups were built from", id="an-item-the-run-did-not-configure-is-a-coded-error"),
])
def test_scope_inputs(site, items, effective, inputs):
    try:
        got = scope_inputs(site, *items, effective)
    except ValueError as e:
        got = str(e)
    assert got == inputs


def test_effective_yaml_is_found_through_the_manifest(tmp_path):
    assert read_effective(RESULTS / "manifest.yaml")["run"]["inputSizes"] == [64, 1024]
    write_text(tmp_path / "manifest.yaml", "schemaVersion: 1\nmode: device\ndeviceId: d\nfiles: {}\n")
    with pytest.raises(ValueError, match="missing_effective"):
        read_effective(tmp_path / "manifest.yaml")
