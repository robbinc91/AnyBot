"""AES-256-GCM encryption at rest and API key masking utilities."""

import base64
import binascii
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_LENGTH = 12
KEY_LENGTH = 32


class DecryptionError(Exception):
    """Raised when ciphertext cannot be decrypted or authenticated."""


def parse_master_key(encoded_key: str) -> bytes:
    """Decode a base64-encoded 32-byte encryption key."""
    raw = encoded_key.strip()
    if not raw:
        raise ValueError("Key must not be empty.")
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Key must be valid base64.") from exc
    if len(key) != KEY_LENGTH:
        raise ValueError(f"Decoded key must be exactly {KEY_LENGTH} bytes.")
    return key


def _build_aad(table: str, row_id: uuid.UUID) -> bytes:
    return f"{table}:{row_id}".encode()


def encrypt_secret(
    plaintext: str,
    *,
    table: str,
    row_id: uuid.UUID,
    key: bytes,
) -> tuple[bytes, bytes]:
    """Encrypt a secret with AES-256-GCM bound to table + row_id via AAD.

    Returns (ciphertext_with_tag, nonce_12_bytes).
    """
    if len(key) != KEY_LENGTH:
        raise ValueError(f"Key must be exactly {KEY_LENGTH} bytes.")
    nonce = os.urandom(NONCE_LENGTH)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), _build_aad(table, row_id))
    return ciphertext, nonce


def decrypt_secret(
    ciphertext: bytes,
    nonce: bytes,
    *,
    table: str,
    row_id: uuid.UUID,
    key: bytes,
) -> str:
    """Decrypt and verify an AES-256-GCM secret bound to table + row_id."""
    if len(key) != KEY_LENGTH:
        raise DecryptionError("Invalid encryption key configuration.")
    if len(nonce) != NONCE_LENGTH:
        raise DecryptionError("Stored credential nonce is invalid.")
    aesgcm = AESGCM(key)
    try:
        plaintext = aesgcm.decrypt(nonce, ciphertext, _build_aad(table, row_id))
        return plaintext.decode("utf-8")
    except (InvalidTag, ValueError, UnicodeDecodeError) as exc:
        raise DecryptionError("Stored credentials could not be decrypted.") from exc


def mask_api_key(plaintext: str | None) -> str | None:
    """Produce a masked hint (e.g. 'sk-...1234'). Keys shorter than 8 chars are fully masked."""
    if not plaintext:
        return None
    if len(plaintext) < 8:
        return "****"
    last4 = plaintext[-4:]
    prefix_head = plaintext[:4]
    if "-" in prefix_head:
        prefix = prefix_head[: prefix_head.index("-") + 1]
    else:
        prefix = plaintext[:3]
    return f"{prefix}...{last4}"
