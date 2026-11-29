"""Vault prefs: the shipping + contact data the Driver fills into checkout forms
(flow step 4), plus a NON-SECRET reference to a native saved card (flow step 5).
There is deliberately no PAN/CVV here — the raw card lives only in the browser's
own saved-payment store / Apple Pay / Link, driven by clicking, never typing.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class ShippingPrefs:
    name: str
    line1: str
    city: str
    postal_code: str
    country: str
    line2: Optional[str] = None
    state: Optional[str] = None


@dataclass
class ContactPrefs:
    email: str
    phone: Optional[str] = None


@dataclass
class CardRef:
    """Enough to pick the right native saved method — NO pan, NO cvv."""

    id: str
    brand: str
    last4: str
    label: Optional[str] = None


@dataclass
class VaultPrefs:
    shipping: ShippingPrefs
    contact: ContactPrefs
    card: Optional[CardRef] = None
    billing: Optional[ShippingPrefs] = None  # separate billing address (SPE-227)


def resolve_pref(prefs: VaultPrefs, pref_key: str) -> Optional[str]:
    """Resolve a driver-supplied pref_key ("shipping.line1", "contact.email") to a
    value, or None when the vault has no entry. The Driver NEVER invents data; a
    required field with no pref pauses the flow to the human."""
    parts = pref_key.split(".", 1)
    if len(parts) != 2:
        return None
    group, fieldname = parts
    source = {"shipping": prefs.shipping, "contact": prefs.contact, "billing": prefs.billing}.get(group)
    if source is None:
        return None
    value = getattr(source, fieldname, None)
    return value if isinstance(value, str) else None


def prefs_to_dict(prefs: VaultPrefs) -> dict:
    return asdict(prefs)


def prefs_from_dict(data: dict) -> VaultPrefs:
    shipping = ShippingPrefs(**data["shipping"])
    contact = ContactPrefs(**data["contact"])
    card = CardRef(**data["card"]) if data.get("card") else None
    billing = ShippingPrefs(**data["billing"]) if data.get("billing") else None
    return VaultPrefs(shipping=shipping, contact=contact, card=card, billing=billing)
