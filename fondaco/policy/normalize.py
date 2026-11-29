"""Domain + currency normalization (vendored from Steelyard, MIT)."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)


def normalize_merchant_domain(value: str) -> str:
    trimmed = value.strip()
    with_scheme = trimmed if _SCHEME_RE.match(trimmed) else f"https://{trimmed}"
    try:
        host = urlsplit(with_scheme).hostname or ""
    except ValueError:
        without = _SCHEME_RE.sub("", trimmed)
        host = without.split("/")[0].split(":")[0]
    host = host.lower().rstrip(".")
    # IDNA / punycode to match the TS domainToASCII behavior.
    try:
        return host.encode("idna").decode("ascii") if host else host
    except (UnicodeError, UnicodeDecodeError):
        return host


def normalize_currency(value: str) -> str:
    return value.strip().upper()
