"""The safety spine (SC4): Fondaco NEVER types or transmits a raw PAN or CVV.
Every field-fill in every driver routes through this guard. If a code path ever
tries to type into a card-number or CVV field, this raises — and a test asserts
it does. We drive native saved-card / Apple Pay / Link buttons instead.
"""
from __future__ import annotations

import re
from typing import Optional

_PAN = [
    r"\bcard[\s_-]*number\b",
    r"\bcardnum",
    r"\bpan\b",
    r"\bccnum",
    r"\bcc[\s_-]*number\b",
    r"\bcredit[\s_-]*card\b",
    r"\bnumero.*(carta|tarjeta|carte)\b",
    r"\bautocomplete=?[\"']?cc-number",
]
_CVV = [
    r"\bcvv\b",
    r"\bcvc\b",
    r"\bcv2\b",
    r"\bcsc\b",
    r"\bsecurity[\s_-]*code\b",
    r"\bcard[\s_-]*code\b",
    r"\bcvv2\b",
    r"\bautocomplete=?[\"']?cc-csc",
]
_EXP = [
    r"\bcard[\s_-]*exp",
    r"\bexp[\s_-]*(date|iry|month|year)\b",
    r"\bautocomplete=?[\"']?cc-exp",
]

_PAN_RE = [re.compile(p, re.IGNORECASE) for p in _PAN]
_CVV_RE = [re.compile(p, re.IGNORECASE) for p in _CVV]
_EXP_RE = [re.compile(p, re.IGNORECASE) for p in _EXP]


class PanFieldError(Exception):
    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"no-PAN invariant: refusing to type into {reason} field ({field})")
        self.field = field


def classify_card_field(descriptor: str) -> Optional[str]:
    """Classify a field descriptor (name/id/label/placeholder/selector/autocomplete,
    concatenated) as 'pan', 'cvv', 'card-expiry', or None if safe."""
    if any(r.search(descriptor) for r in _PAN_RE):
        return "pan"
    if any(r.search(descriptor) for r in _CVV_RE):
        return "cvv"
    if any(r.search(descriptor) for r in _EXP_RE):
        return "card-expiry"
    return None


def assert_not_card_field(descriptor: str) -> None:
    kind = classify_card_field(descriptor)
    if kind:
        raise PanFieldError(descriptor, kind)
