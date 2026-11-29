"""The Driver surface the checkout flow runs against. The mock driver (tests) and
the browser-use driver (live) both subclass BaseBrowserDriver, which makes the
two model-proof choke points structural: goto() always runs the nav allowlist
guard, fill_field() always runs the no-PAN guard. A subclass only implements the
_do_* hooks and cannot skip them.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal, Optional, Union

from .nav_guard import assert_navigation_allowed
from .no_pan_guard import assert_not_card_field


@dataclass
class FieldDescriptor:
    name: str
    label: Optional[str] = None
    selector: Optional[str] = None
    autocomplete: Optional[str] = None
    placeholder: Optional[str] = None
    required: bool = False
    pref_key: Optional[str] = None  # which vault pref supplies this field's value


@dataclass
class ProductCandidate:
    ref: str              # opaque handle the driver understands
    title: str
    price: int            # minor units (cents)
    currency: str
    variant: Optional[str] = None
    url: Optional[str] = None


@dataclass
class OrderLineItem:
    title: str
    qty: int
    amount: int           # minor units, line total


@dataclass
class OrderSummary:
    merchant_domain: str
    line_items: list[OrderLineItem]
    total: int            # minor units, grand total incl. tax + shipping
    currency: str


PaymentMethodKind = Literal[
    "saved-card", "apple-pay", "shop-pay", "google-pay", "link", "paypal", "raw-pan-form", "other"
]


@dataclass
class PaymentMethod:
    ref: str
    kind: PaymentMethodKind
    label: str


# Settlement signals. "placed" in the DOM is NOT settlement — only Settled is.
@dataclass
class Settled:
    reference: str
    status: Literal["settled"] = "settled"


@dataclass
class PlacedUnconfirmed:
    status: Literal["placed_unconfirmed"] = "placed_unconfirmed"


@dataclass
class CvvRequired:
    status: Literal["cvv_required"] = "cvv_required"


@dataclass
class FraudHold:
    status: Literal["fraud_hold"] = "fraud_hold"


@dataclass
class Challenge:
    kind: Literal["3ds", "captcha", "login"]
    status: Literal["challenge"] = "challenge"


@dataclass
class Failed:
    reason: str
    status: Literal["failed"] = "failed"


SettlementSignal = Union[Settled, PlacedUnconfirmed, CvvRequired, FraudHold, Challenge, Failed]


class BaseBrowserDriver(ABC):
    def __init__(self, allowlist: list[str]) -> None:
        self.allowlist = list(allowlist)
        self._url = ""

    async def goto(self, url: str) -> None:
        # Choke point #1: in code, before anything loads.
        assert_navigation_allowed(url, self.allowlist)
        self._url = url
        await self._do_goto(url)

    def current_url(self) -> str:
        return self._url

    def _guard_field(self, field_desc: FieldDescriptor) -> None:
        # The safety spine. Concatenate every signal so a card/CVV field is caught
        # no matter which attribute reveals it. Shared by fill_field + fill_fields.
        descriptor = " ".join(
            s for s in (field_desc.name, field_desc.label, field_desc.selector, field_desc.autocomplete, field_desc.placeholder, field_desc.pref_key) if s
        )
        assert_not_card_field(descriptor)

    async def fill_field(self, field_desc: FieldDescriptor, value: str) -> None:
        self._guard_field(field_desc)
        await self._do_fill_field(field_desc, value)

    async def fill_fields(self, pairs: list[tuple["FieldDescriptor", str]]) -> None:
        """Fill several fields. Default: a guarded loop. Drivers that can batch
        (e.g. one browser-use task) override this. Every pair is still guarded —
        a card/CVV field raises before anything is typed (SPE-210)."""
        for field_desc, value in pairs:
            await self.fill_field(field_desc, value)

    async def advance_to_final_total(self) -> None:
        """Advance the checkout (e.g. select a shipping method) until the FINAL
        total incl. shipping/tax is shown, stopping before payment. Default no-op;
        engines that can progress the flow override this (SPE-223)."""
        return None

    # Subclass hooks — never see unguarded navigation or card fields.
    @abstractmethod
    async def _do_goto(self, url: str) -> None: ...

    @abstractmethod
    async def _do_fill_field(self, field_desc: FieldDescriptor, value: str) -> None: ...

    @abstractmethod
    async def search(self, query: str) -> None: ...

    @abstractmethod
    async def observe_products(self) -> list[ProductCandidate]: ...

    @abstractmethod
    async def add_to_cart(self, ref: str) -> None: ...

    @abstractmethod
    async def goto_checkout(self) -> None: ...

    @abstractmethod
    async def required_fields(self) -> list[FieldDescriptor]: ...

    @abstractmethod
    async def list_payment_methods(self) -> list[PaymentMethod]: ...

    @abstractmethod
    async def select_payment_method(self, ref: str) -> None: ...

    @abstractmethod
    async def extract_order_summary(self) -> OrderSummary: ...

    @abstractmethod
    async def submit_payment(self) -> None: ...

    @abstractmethod
    async def settlement_signal(self) -> SettlementSignal: ...

    @abstractmethod
    async def close(self) -> None: ...
