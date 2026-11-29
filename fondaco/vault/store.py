"""The encrypted local vault store. Holds shipping/contact prefs + the non-secret
card reference, sealed with AES-256-GCM. Key and data are 0600 files under a dir
that defaults to ~/.fondaco. No hosted service, no OS keychain (CONTEXT dec. 5).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from . import crypto
from .prefs import VaultPrefs, prefs_from_dict, prefs_to_dict

_OWNER_ONLY = 0o600
_OWNER_ONLY_DIR = 0o700


class VaultStore:
    def __init__(self, dir: Optional[str] = None) -> None:
        self.dir = Path(dir) if dir else Path.home() / ".fondaco"
        self._key_path = self.dir / "key"
        self._data_path = self.dir / "prefs.enc"

    def _ensure_dir(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True, mode=_OWNER_ONLY_DIR)

    def get_or_create_key(self) -> bytes:
        self._ensure_dir()
        if self._key_path.exists():
            key = self._key_path.read_bytes()
            if len(key) != crypto.VAULT_KEY_BYTES:
                raise ValueError(f"corrupt vault keyfile at {self._key_path}")
            return key
        key = crypto.generate_key()
        self._key_path.write_bytes(key)
        os.chmod(self._key_path, _OWNER_ONLY)
        return key

    def save_prefs(self, prefs: VaultPrefs) -> None:
        self._ensure_dir()
        key = self.get_or_create_key()
        blob = crypto.seal(key, json.dumps(prefs_to_dict(prefs)).encode("utf-8"))
        self._data_path.write_bytes(blob)
        os.chmod(self._data_path, _OWNER_ONLY)

    def load_prefs(self) -> Optional[VaultPrefs]:
        if not self._data_path.exists():
            return None
        key = self.get_or_create_key()
        plaintext = crypto.open(key, self._data_path.read_bytes())
        return prefs_from_dict(json.loads(plaintext.decode("utf-8")))
