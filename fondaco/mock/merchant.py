"""A local, in-memory fake merchant — the mock fixture. It stands in for a real
checkout page so the ENTIRE flow (drive -> policy-gate -> handoff -> settlement)
is proven with no real card and no network. The live run of the same flow on a
real merchant is the human-gated spike.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from ..driver.base import (
    FieldDescriptor,
    OrderLineItem,
    PaymentMethod,
    ProductCandidate,
    Settled,
    SettlementSignal,
    Failed,
    PlacedUnconfirmed,
    FraudHold,
)


@dataclass
class MockMerchantConfig:
    domain: str
    start_url: str
    products: list[ProductCandidate]
    required_fields: list[FieldDescriptor]
    payment_methods: list[PaymentMethod]
    settlement: SettlementSignal
    line_items: Optional[list[OrderLineItem]] = None
    extra_charges: int = 0


def _default_fields() -> list[FieldDescriptor]:
    return [
        FieldDescriptor(name="email", pref_key="contact.email", required=True),
        FieldDescriptor(name="fullName", pref_key="shipping.name", required=True),
        FieldDescriptor(name="address1", pref_key="shipping.line1", required=True),
        FieldDescriptor(name="city", pref_key="shipping.city", required=True),
        FieldDescriptor(name="postalCode", pref_key="shipping.postal_code", required=True),
        FieldDescriptor(name="country", pref_key="shipping.country", required=True),
    ]


_SAVED_CARD = PaymentMethod(ref="pm_saved_visa", kind="saved-card", label="Visa ending 4242 (saved)")


def _widget() -> ProductCandidate:
    return ProductCandidate(ref="sku-widget", title="Blue Widget", price=2499, currency="USD", variant="Blue", url="https://mock.shop.test/products/blue-widget")


def happy_path_merchant() -> MockMerchantConfig:
    return MockMerchantConfig(
        domain="mock.shop.test",
        start_url="https://mock.shop.test/",
        products=[_widget(), replace(_widget(), ref="sku-widget-red", title="Red Widget", variant="Red")],
        required_fields=_default_fields(),
        payment_methods=[_SAVED_CARD, PaymentMethod(ref="pm_link", kind="link", label="Link")],
        extra_charges=500,
        settlement=Settled(reference="mock_pi_ok"),
    )


def unsupported_stack_merchant() -> MockMerchantConfig:
    c = happy_path_merchant()
    return replace(c, payment_methods=[PaymentMethod(ref="pm_raw", kind="raw-pan-form", label="Enter card details")], settlement=Failed(reason="unreachable: raw-PAN only"))


def unconfirmed_merchant() -> MockMerchantConfig:
    return replace(happy_path_merchant(), settlement=PlacedUnconfirmed())


def fraud_hold_merchant() -> MockMerchantConfig:
    return replace(happy_path_merchant(), settlement=FraudHold())


def missing_field_merchant() -> MockMerchantConfig:
    c = happy_path_merchant()
    return replace(c, required_fields=[*_default_fields(), FieldDescriptor(name="taxId", pref_key="shipping.taxId", required=True)])
