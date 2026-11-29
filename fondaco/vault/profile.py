"""The Profile concept (SPE-225): the stored identity for a person — shipping +
billing address, email, and one or more NON-SECRET card references (a profile can
have multiple cards, with a default). Still no PAN/CVV anywhere; the real card
lives in the browser's own saved-payment store / Apple Pay / Link.

The checkout flow consumes a VaultPrefs view (shipping + contact.email + the
selected card), produced by profile_to_prefs(). Profiles are stored encrypted in
the vault, keyed by id, so multiple people can be kept.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from .prefs import CardRef, ContactPrefs, ShippingPrefs, VaultPrefs


@dataclass
class Address:
    name: str
    line1: str
    city: str
    postal_code: str
    country: str
    line2: Optional[str] = None
    state: Optional[str] = None
    phone: Optional[str] = None


@dataclass
class Profile:
    id: str
    email: str
    shipping: Address
    name: Optional[str] = None                 # person's name (defaults to shipping.name)
    billing: Optional[Address] = None          # defaults to shipping when None
    cards: list[CardRef] = field(default_factory=list)
    default_card_id: Optional[str] = None

    def billing_address(self) -> Address:
        return self.billing or self.shipping

    def select_card(self, card_id: Optional[str] = None) -> Optional[CardRef]:
        if card_id is not None:
            return next((c for c in self.cards if c.id == card_id), None)
        if self.default_card_id is not None:
            card = next((c for c in self.cards if c.id == self.default_card_id), None)
            if card is not None:
                return card
        return self.cards[0] if self.cards else None


def _address_to_shipping(a: Address) -> ShippingPrefs:
    return ShippingPrefs(
        name=a.name, line1=a.line1, city=a.city, postal_code=a.postal_code,
        country=a.country, line2=a.line2, state=a.state,
    )


def profile_to_prefs(profile: Profile, card_id: Optional[str] = None) -> VaultPrefs:
    """Resolve a Profile into the VaultPrefs view the checkout flow consumes:
    shipping from the profile's shipping address, contact email/phone, and the
    chosen (default or specified) card reference."""
    return VaultPrefs(
        shipping=_address_to_shipping(profile.shipping),
        contact=ContactPrefs(email=profile.email, phone=profile.shipping.phone),
        card=profile.select_card(card_id),
        billing=_address_to_shipping(profile.billing_address()),
    )


# -- serialization --------------------------------------------------------

def profile_to_dict(profile: Profile) -> dict:
    return asdict(profile)


def profile_from_dict(data: dict) -> Profile:
    shipping = Address(**data["shipping"])
    billing = Address(**data["billing"]) if data.get("billing") else None
    cards = [CardRef(**c) for c in data.get("cards", [])]
    return Profile(
        id=data["id"],
        email=data["email"],
        shipping=shipping,
        name=data.get("name"),
        billing=billing,
        cards=cards,
        default_card_id=data.get("default_card_id"),
    )
