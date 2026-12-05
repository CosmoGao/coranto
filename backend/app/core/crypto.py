import base64
import binascii
import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import Settings

PREFIX = "v1:"
NONCE_BYTES = 12
TAG_BYTES = 16


class CredentialDecryptionError(ValueError):
    pass


def _derive(secret: bytes) -> AESGCM:
    if len(secret) < 32:
        raise ValueError("凭据主密钥至少需要 32 字节")
    return AESGCM(
        HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=b"coranto-credential-aead-v1",
        ).derive(secret)
    )


def credential_aad(table: str, record_id: UUID, field: str) -> bytes:
    return f"{table}:{record_id}:{field}".encode()


class CredentialCipher:
    def __init__(self, secret: bytes, previous_secret: bytes | None = None) -> None:
        self._current = _derive(secret)
        self._previous = _derive(previous_secret) if previous_secret else None

    @classmethod
    def from_settings(cls, settings: Settings) -> "CredentialCipher":
        previous = settings.coranto_secret_key_previous
        return cls(
            settings.coranto_secret_key.get_secret_value().encode(),
            previous.get_secret_value().encode() if previous else None,
        )

    def encrypt(self, plaintext: bytes, *, aad: bytes) -> str:
        if not aad:
            raise ValueError("加密凭据需要绑定记录上下文")
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = self._current.encrypt(nonce, plaintext, aad)
        return PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")

    def decrypt(self, value: str, *, aad: bytes) -> bytes:
        if not value.startswith(PREFIX) or not aad:
            raise CredentialDecryptionError("凭据版本或上下文无效")
        try:
            raw = base64.b64decode(value[len(PREFIX) :], altchars=b"-_", validate=True)
        except (ValueError, binascii.Error):
            raise CredentialDecryptionError("凭据格式无效") from None
        if len(raw) < NONCE_BYTES + TAG_BYTES:
            raise CredentialDecryptionError("凭据格式无效")
        for cipher in (self._current, self._previous):
            if cipher is not None:
                try:
                    return cipher.decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], aad)
                except InvalidTag:
                    continue
        raise CredentialDecryptionError("无法认证凭据")
