"""Domain glob matching (vendored from Steelyard, MIT).

Supports ``*`` (one label) and ``**`` (one or more labels), matched right-to-left
over dot-separated host labels.
"""
from __future__ import annotations

from .normalize import normalize_merchant_domain


def domain_matches(pattern: str, candidate: str) -> bool:
    p = normalize_merchant_domain(pattern).split(".")
    c = normalize_merchant_domain(candidate).split(".")
    return _match(p, c)


def _match(pattern: list[str], candidate: list[str]) -> bool:
    if not pattern:
        return len(candidate) == 0
    head, tail = pattern[0], pattern[1:]
    if head == "**":
        if not tail:
            return len(candidate) > 0
        return any(_match(tail, candidate[i:]) for i in range(len(candidate))) or _match(tail, candidate)
    if not candidate:
        return False
    if head == "*" or head == candidate[0]:
        return _match(tail, candidate[1:])
    return False
