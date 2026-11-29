"""Choke point #1 (SC3a): every navigation is checked against the policy
merchant_domain allowlist IN CODE, before the browser loads anything. The model
is never trusted to decide whether a domain is allowed.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from ..policy.glob import domain_matches
from ..policy.normalize import normalize_merchant_domain

_SCHEME_RE = re.compile(r"^([a-z][a-z0-9+.-]*):", re.IGNORECASE)
_SCHEME_SLASHES_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)


class NavigationBlockedError(Exception):
    def __init__(self, url: str, domain: str, allowlist: list[str]) -> None:
        super().__init__(
            f"navigation to {domain} blocked: not on the policy merchant_domain "
            f"allowlist [{', '.join(allowlist) or '<empty>'}]"
        )
        self.url = url
        self.domain = domain


def host_of(url: str) -> str:
    """Host for a URL, defaulting a scheme-less value to https. Rejects any
    non-http(s) scheme (data:, file:, javascript:, chrome:…)."""
    trimmed = url.strip()
    m = _SCHEME_RE.match(trimmed)
    if m:
        scheme = m.group(1).lower()
        if scheme not in ("http", "https"):
            raise ValueError(f"refusing non-http(s) navigation scheme: {scheme}:")
    with_scheme = trimmed if _SCHEME_SLASHES_RE.match(trimmed) else f"https://{trimmed}"
    host = urlsplit(with_scheme).hostname
    if not host:
        raise ValueError(f"invalid navigation URL: {url}")
    return normalize_merchant_domain(host)


def assert_navigation_allowed(url: str, allowlist: list[str]) -> str:
    """Default-deny: an empty allowlist blocks everything. Returns the normalized
    host when allowed; raises NavigationBlockedError otherwise."""
    domain = host_of(url)
    if not any(domain_matches(p, domain) for p in allowlist):
        raise NavigationBlockedError(url, domain, allowlist)
    return domain
