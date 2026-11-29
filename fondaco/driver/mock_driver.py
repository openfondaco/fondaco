"""The MOCK driver. Drives the in-memory fake merchant so the whole checkout flow
is exercised in tests with no browser, no network, no real card. It subclasses
BaseBrowserDriver, inheriting the nav-allowlist + no-PAN guards — the same
structural guarantees the live browser-use driver gets. It records what it did so
tests can assert (e.g. "no card field was ever filled").
"""
from __future__ import annotations

from typing import Optional

from .base import (
    BaseBrowserDriver,
    FieldDescriptor,
    Failed,
    OrderLineItem,
    OrderSummary,
    PaymentMethod,
    ProductCandidate,
    SettlementSignal,
)
from ..mock.merchant import MockMerchantConfig


class MockBrowserDriver(BaseBrowserDriver):
    def __init__(self, config: MockMerchantConfig, allowlist: list[str]) -> None:
        super().__init__(allowlist)
        self.config = config
        self.filled: list[tuple[FieldDescriptor, str]] = []
        self.picked_product_ref: Optional[str] = None
        self.selected_payment_ref: Optional[str] = None
        self.submitted = False
        self.closed = False

    async def _do_goto(self, url: str) -> None:
        pass  # the mock has no real page to load

    async def _do_fill_field(self, field_desc: FieldDescriptor, value: str) -> None:
        self.filled.append((field_desc, value))

    async def search(self, query: str) -> None:
        pass  # mock catalog is already "loaded"

    async def observe_products(self) -> list[ProductCandidate]:
        return list(self.config.products)

    async def add_to_cart(self, ref: str) -> None:
        self.picked_product_ref = ref

    async def goto_checkout(self) -> None:
        await self.goto(f"https://{self.config.domain}/checkout")

    async def required_fields(self) -> list[FieldDescriptor]:
        return self.config.required_fields

    async def list_payment_methods(self) -> list[PaymentMethod]:
        return self.config.payment_methods

    async def select_payment_method(self, ref: str) -> None:
        self.selected_payment_ref = ref

    async def extract_order_summary(self) -> OrderSummary:
        picked = next((p for p in self.config.products if p.ref == self.picked_product_ref), self.config.products[0])
        line_items = self.config.line_items or [OrderLineItem(title=picked.title, qty=1, amount=picked.price)]
        subtotal = sum(li.amount for li in line_items)
        return OrderSummary(
            merchant_domain=self.config.domain,
            line_items=line_items,
            total=subtotal + self.config.extra_charges,
            currency=picked.currency,
        )

    async def submit_payment(self) -> None:
        self.submitted = True

    async def settlement_signal(self) -> SettlementSignal:
        if not self.submitted:
            return Failed(reason="settlement queried before payment submitted")
        return self.config.settlement

    async def close(self) -> None:
        self.closed = True
