"""AES-256-GCM sealing for the local vault (CONTEXT decision 5). The key lives in
a 0600 keyfile under ~/.fondaco — NOT the OS keychain, so Fondaco works in
headless/non-login sessions. Password-manager posture for your OWN card prefs;
there is no PAN here anyway (see prefs.py).
"""
from __future__ import annotations

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VAULT_KEY_BYTES = 32
_NONCE_BYTES = 12
_FORMAT_VERSION = 1


def generate_key() -> bytes:
    return AESGCM.generate_key(bit_length=256)


def seal(key: bytes, plaintext: bytes) -> bytes:
    """Seal -> [version][nonce(12)][ciphertext+tag]."""
    _assert_key(key)
    nonce = os.urandom(_NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext, None)
    return bytes([_FORMAT_VERSION]) + nonce + ct


def open(key: bytes, blob: bytes) -> bytes:  # noqa: A001 - mirrors the TS name
    _assert_key(key)
    if len(blob) < 1 + _NONCE_BYTES + 16:
        raise ValueError("vault blob is truncated")
    if blob[0] != _FORMAT_VERSION:
        raise ValueError(f"unsupported vault format version {blob[0]}")
    nonce = blob[1 : 1 + _NONCE_BYTES]
    ct = blob[1 + _NONCE_BYTES :]
    # GCM auth failure raises InvalidTag — tamper detection is the point.
    return AESGCM(key).decrypt(nonce, ct, None)


def _assert_key(key: bytes) -> None:
    if len(key) != VAULT_KEY_BYTES:
        raise ValueError(f"vault key must be {VAULT_KEY_BYTES} bytes")
