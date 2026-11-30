"""A producer feeds a consumer's key parameter when their catalogue entries' key types are one; an unknown side cannot rule the pair out."""
from dataclasses import replace

import pytest

from perfrepair.dto.site import Scope, scope_id
from perfrepair.scope.units.producers import _family_fits

BASE = Scope(scope_id("app", "A.java", "f", 3, "T.getInstance"), "app", "A.java", 3, "T.getInstance", "f", 1, 9, "KeyGenerator", "AES", None, "default")


def fits(producer, consumer):
    return _family_fits(replace(BASE, engineType=producer[0], algorithm=producer[1]), replace(BASE, engineType=consumer[0], algorithm=consumer[1]))


# id, the producer and the consumer (engine type, algorithm) -> whether the producer can feed the consumer's key
@pytest.mark.parametrize("producer, consumer, fit", [
    pytest.param(("KeyGenerator", "AES"), ("Cipher", "AES/GCM/NoPadding"), True, id="aes"),
    pytest.param(("KeyGenerator", "ChaCha20"), ("Cipher", "ChaCha20-Poly1305"), True, id="chacha20"),
    pytest.param(("KeyPairGenerator", "EC"), ("Signature", "SHA256withECDSA"), True, id="ec"),
    pytest.param(("KeyGenerator", "CHACHA"), ("Cipher", "ChaCha20-Poly1305"), False, id="another-key-type"),
    pytest.param(("KeyGenerator", "AES"), ("Mac", "HmacSHA256"), False, id="an-aes-key-is-no-hmac-key"),
    pytest.param(("KeyGenerator", "NoSuchGenerator"), ("Cipher", "AES/GCM/NoPadding"), True, id="an-unknown-name-cannot-rule-the-pair-out"),
    pytest.param(("KeyGenerator", None), ("Cipher", "AES/GCM/NoPadding"), True, id="no-name-cannot-rule-the-pair-out"),
])
def test_fits(producer, consumer, fit):
    assert fits(producer, consumer) is fit
