import os

import pytest

from fondaco.vault import crypto
from fondaco.vault.prefs import CardRef, ContactPrefs, ShippingPrefs, VaultPrefs
from fondaco.vault.store import VaultStore

PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada Lovelace", line1="1 Analytical Way", city="London", postal_code="EC1A 1AA", country="GB"),
    contact=ContactPrefs(email="ada@example.com", phone="+44 20 7946 0000"),
    card=CardRef(id="pm_saved_visa", brand="visa", last4="4242"),
)


def test_seal_open_roundtrip():
    key = crypto.generate_key()
    assert crypto.open(key, crypto.seal(key, b"secret shipping prefs")) == b"secret shipping prefs"


def test_tamper_fails():
    key = crypto.generate_key()
    blob = bytearray(crypto.seal(key, b"x"))
    blob[-1] ^= 0xFF
    with pytest.raises(Exception):
        crypto.open(key, bytes(blob))


def test_wrong_key_fails():
    blob = crypto.seal(crypto.generate_key(), b"x")
    with pytest.raises(Exception):
        crypto.open(crypto.generate_key(), blob)


def test_store_roundtrip(tmp_path):
    VaultStore(str(tmp_path)).save_prefs(PREFS)
    assert VaultStore(str(tmp_path)).load_prefs() == PREFS


def test_store_files_are_0600(tmp_path):
    VaultStore(str(tmp_path)).save_prefs(PREFS)
    assert (os.stat(tmp_path / "key").st_mode & 0o777) == 0o600
    assert (os.stat(tmp_path / "prefs.enc").st_mode & 0o777) == 0o600


def test_data_not_plaintext(tmp_path):
    VaultStore(str(tmp_path)).save_prefs(PREFS)
    raw = (tmp_path / "prefs.enc").read_bytes()
    assert b"ada@example.com" not in raw


def test_load_none_when_empty(tmp_path):
    assert VaultStore(str(tmp_path)).load_prefs() is None


def test_corrupt_keyfile_rejected(tmp_path):
    (tmp_path / "key").write_bytes(b"too-short")
    with pytest.raises(ValueError, match="corrupt vault keyfile"):
        VaultStore(str(tmp_path)).get_or_create_key()
