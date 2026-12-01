"""The providers tree read one way: entries in document order, a missing or null branch read as empty, a trial's not-runnable verdict."""
import pytest

from cryptobench.shared.settings.providers_tree import entries, keys, not_runnable

TREE = {"providers": {"P": {"Cipher": {"AES": {"runs": False, "reason": "r"}, "DES": None}, "Mac": None}, "Q": None}}


@pytest.mark.parametrize("document, section, walked", [
    (TREE, "providers", [("P", "Cipher", "AES", {"runs": False, "reason": "r"}), ("P", "Cipher", "DES", None)]),
    ({"providers": None}, "providers", []),
    ({}, "providers", []),
    ({"items": {"P": {"T": {"n": {"build": "b"}}}}}, "items", [("P", "T", "n", {"build": "b"})]),
], ids=["null-type-and-provider-skipped", "null-providers", "no-providers", "a-named-section"])
def test_entries(document, section, walked):
    assert list(entries(document, section)) == walked


@pytest.mark.parametrize("provider, engine_type, found", [
    ("P", "Cipher", {"AES": {"runs": False, "reason": "r"}, "DES": None}),
    ("P", "Mac", {}),
    ("Q", "Cipher", {}),
    ("R", "Cipher", {}),
], ids=["present", "null-type", "null-provider", "absent-provider"])
def test_keys(provider, engine_type, found):
    assert keys(TREE, provider, engine_type) == found


@pytest.mark.parametrize("entry, refused", [({"runs": False}, True), ({"runs": True}, False), ({}, False), (None, False), ("x", False)],
                         ids=["runs-false", "runs-true", "no-verdict", "null", "not-a-mapping"])
def test_not_runnable(entry, refused):
    assert not_runnable(entry) == refused
