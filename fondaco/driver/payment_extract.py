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


def normalize_methods(methods: list[dict]) -> list[dict]:
    """Dedupe by kind (first label wins) and drop a bare raw-PAN-form when any
    native wallet is present (the card form is just the fallback input)."""
    found: dict[str, str] = {}
    for m in methods or []:
        kind = m.get("kind")
        if kind and kind not in found:
            found[kind] = m.get("label") or kind
    if any(k in _NATIVE for k in found) and "raw-pan-form" in found:
        found.pop("raw-pan-form", None)
    return [{"kind": k, "label": v} for k, v in found.items()]


def methods_from_actions(actions: list[dict]) -> list[dict]:
    """Classify observed interactive elements into payment methods (in-viewport)."""
    out = []
    for a in actions or []:
        text = " ".join(str(a.get(k, "")) for k in ("label", "role", "selector", "value"))
        kind = classify_payment_label(text)
        if kind:
            out.append({"kind": kind, "label": a.get("label") or kind})
    return normalize_methods(out)


# Whole-document DOM scan (SPE-224): wallets are often above the fold or inside
# cross-origin iframes (PayPal/Google Pay), which the in-viewport observe misses.
# We detect iframes by title/src and buttons by aria-label/class/text, plus a card
# input — without ever reading a card value (no-PAN intact).
PAYMENT_JS = r"""
(() => {
  const kinds = new Set();
  const add = (k) => kinds.add(k);
  const classify = (t) => {
    t = (t || '').toLowerCase();
    if (/shop\s*pay|shoppay/.test(t)) return 'shop-pay';
    if (/apple\s*pay/.test(t)) return 'apple-pay';
    if (/google\s*pay|gpay/.test(t)) return 'google-pay';
    if (/paypal/.test(t)) return 'paypal';
    if (/\blink\b/.test(t) && /pay|checkout/.test(t)) return 'link';
    return null;
  };
  for (const el of document.querySelectorAll('button,[role=button],a,[data-testid],[aria-label]')) {
    const t = (el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('data-testid') || '') + ' ' +
              (el.className ? el.className.toString() : '') + ' ' + (el.textContent || '').slice(0, 40);
    const k = classify(t); if (k) add(k);
  }
  for (const f of document.querySelectorAll('iframe')) {
    const k = classify((f.getAttribute('title') || '') + ' ' + (f.getAttribute('name') || '') + ' ' + (f.src || ''));
    if (k) add(k);
  }
  const card = document.querySelector(
    'input[autocomplete*="cc-number"],input[name*="number" i][name*="card" i],input[id*="cardnumber" i],input[name="number"]'
  );
  const methods = [...kinds].map(k => ({ kind: k, label: k }));
  if (card) methods.push({ kind: 'raw-pan-form', label: 'Card number' });
  return methods;
})()
"""
