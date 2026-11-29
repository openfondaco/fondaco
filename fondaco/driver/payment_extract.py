"""DOM/actions-based payment-method detection (SPE-224).

LLM classification of the payment step is unreliable — it misread Shopify's card
form as raw-PAN-only, missing the Shop Pay / PayPal / Google Pay wallets. Instead
we classify from the engine's observed interactive elements (jev's `observe`
actions are frame-aware, so wallet buttons inside iframes are seen). Rule: if a
native wallet exists, NEVER report raw-PAN-only.
"""
from __future__ import annotations

import re
from typing import Optional

from .base import PaymentMethodKind

# Ordered: first match wins. Patterns match an element's label/aria/role text.
_PATTERNS: list[tuple[PaymentMethodKind, re.Pattern]] = [
    ("apple-pay", re.compile(r"apple\s*pay", re.I)),
    ("shop-pay", re.compile(r"shop\s*pay|shoppay", re.I)),
    ("google-pay", re.compile(r"google\s*pay|g\s*pay|gpay", re.I)),
    ("paypal", re.compile(r"paypal", re.I)),
    ("link", re.compile(r"pay with link|stripe link", re.I)),
    ("saved-card", re.compile(r"\b(use|saved)\b.*(card|ending|•{2,})|ending in \d{4}", re.I)),
    ("raw-pan-form", re.compile(r"card number|credit\s*card number|\bcardnumber\b|autocomplete=?\"?cc-number", re.I)),
]

_NATIVE = {"apple-pay", "shop-pay", "google-pay", "paypal", "link", "saved-card"}


def classify_payment_label(text: str) -> Optional[PaymentMethodKind]:
    for kind, rx in _PATTERNS:
        if rx.search(text or ""):
            return kind
    return None


def methods_from_actions(actions: list[dict]) -> list[dict]:
    """Classify observed interactive elements into payment methods, deduped by kind.
    If any native wallet is found, drop a bare raw-PAN-form (the card form is just
    the fallback input, not the only option)."""
    found: dict[str, str] = {}
    for a in actions or []:
        text = " ".join(str(a.get(k, "")) for k in ("label", "role", "selector", "value"))
        kind = classify_payment_label(text)
        if kind and kind not in found:
            found[kind] = (a.get("label") or kind)
    if any(k in _NATIVE for k in found) and "raw-pan-form" in found:
        found.pop("raw-pan-form", None)
    return [{"kind": k, "label": v} for k, v in found.items()]
