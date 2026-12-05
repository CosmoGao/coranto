import base64
from uuid import uuid4

import pytest

from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad


def test_gcm_round_trip_uses_distinct_nonces_and_binds_record():
    cipher = CredentialCipher(b"x" * 32)
    aad = credential_aad("sources", uuid4(), "encrypted_credentials")
    plaintext = '{"cookie":"测试值"}'.encode()
    first = cipher.encrypt(plaintext, aad=aad)
    second = cipher.encrypt(plaintext, aad=aad)
    assert first.startswith("v1:") and first != second
    assert cipher.decrypt(first, aad=aad) == cipher.decrypt(second, aad=aad) == plaintext
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt(first, aad=credential_aad("sources", uuid4(), "encrypted_credentials"))


def test_gcm_rejects_tamper_unsupported_version_and_wrong_key():
    cipher = CredentialCipher(b"x" * 32)
    aad = b"fixture"
    value = cipher.encrypt(b"test", aad=aad)
    tampered = bytearray(base64.urlsafe_b64decode(value[3:]))
    tampered[-1] ^= 1
    bad_values = [
        "v2:" + value[3:],
        "v1:???",
        "v1:AA==",
        "v1:" + base64.urlsafe_b64encode(tampered).decode(),
    ]
    for bad in bad_values:
        with pytest.raises(CredentialDecryptionError):
            cipher.decrypt(bad, aad=aad)
    with pytest.raises(CredentialDecryptionError):
        CredentialCipher(b"y" * 32).decrypt(value, aad=aad)


def test_previous_key_is_read_only_and_empty_context_is_rejected():
    old = CredentialCipher(b"x" * 32)
    rotated = CredentialCipher(b"y" * 32, b"x" * 32)
    aad = b"fixture"
    assert rotated.decrypt(old.encrypt(b"test", aad=aad), aad=aad) == b"test"
    with pytest.raises(CredentialDecryptionError):
        old.decrypt(rotated.encrypt(b"test", aad=aad), aad=aad)
    with pytest.raises(ValueError):
        old.encrypt(b"test", aad=b"")
    with pytest.raises(ValueError):
        CredentialCipher(b"short")
