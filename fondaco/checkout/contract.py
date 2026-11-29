"""The agent-first return contract (SC2). Every checkout() call returns a tagged
result carrying an explicit next_action, so a calling agent never has to guess
what to do next. A blind re-call with the same idempotency_key never produces a
second order (see idempotency.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional, Union

from ..driver.base import OrderLineItem
from ..policy.evaluate import PolicySpendContext
from ..policy.parse import ParsedPolicyDocument
from ..vault.prefs import VaultPrefs

# done: terminal success. relay_and_wait: show the human, then resume_after_approval
# (NOT a retry). stop: terminal failure. retry: transient. restart: session expired.
NextAction = Literal["done", "relay_and_wait", "stop", "retry", "restart"]

# Why the human is being asked. "payment_authentication" is the baseline invariant
# (a human authenticates EVERY payment); the others are specific triggers.
ApprovalReason = Literal["payment_authentication", "policy_approval_required", "3ds", "captcha", "login"]


@dataclass
class ApprovalCard:
    merchant_domain: str
    total: int
    currency: str
    line_items: list[OrderLineItem]
    reason: ApprovalReason
    expires_at: int  # epoch ms after which the resume_token is dead


@dataclass
class Receipt:
    merchant_domain: str
    total: int
    currency: str
    line_items: list[OrderLineItem]
    settlement_reference: str  # confirmed settlement, NOT a DOM "order placed"


@dataclass
class ReceiptResult:
    idempotency_key: str
    receipt: Receipt
    status: Literal["RECEIPT"] = "RECEIPT"
    next_action: Literal["done"] = "done"


@dataclass
class NeedsApproval:
    idempotency_key: str
    resume_token: str
    approval: ApprovalCard
    status: Literal["NEEDS_APPROVAL"] = "NEEDS_APPROVAL"
    next_action: Literal["relay_and_wait"] = "relay_and_wait"
    retryable: Literal[False] = False


@dataclass
class NeedsManual:
    idempotency_key: str
    reason: str
    detail: str
    status: Literal["NEEDS_MANUAL"] = "NEEDS_MANUAL"
    next_action: Literal["relay_and_wait"] = "relay_and_wait"
    retryable: Literal[False] = False


@dataclass
class DeniedResult:
    idempotency_key: str
    reason: str
    status: Literal["DENIED"] = "DENIED"
    next_action: Literal["stop"] = "stop"
    retryable: Literal[False] = False


@dataclass
class FailedResult:
    idempotency_key: str
    reason: str
    retryable: bool
    status: Literal["FAILED"] = "FAILED"
    next_action: Literal["stop", "retry"] = "stop"


@dataclass
class ExpiredResult:
    idempotency_key: str
    status: Literal["EXPIRED"] = "EXPIRED"
    next_action: Literal["restart"] = "restart"
    retryable: Literal[True] = True


CheckoutResult = Union[ReceiptResult, NeedsApproval, NeedsManual, DeniedResult, FailedResult, ExpiredResult]


def is_terminal(result: CheckoutResult) -> bool:
    return result.status in ("RECEIPT", "DENIED") or result.next_action == "stop"


def needs_relay(result: CheckoutResult) -> bool:
    return result.next_action == "relay_and_wait"


def failed(key: str, reason: str, retryable: bool) -> FailedResult:
    return FailedResult(idempotency_key=key, reason=reason, retryable=retryable, next_action="retry" if retryable else "stop")


def manual(key: str, reason: str, detail: str) -> NeedsManual:
    return NeedsManual(idempotency_key=key, reason=reason, detail=detail)


# -- public checkout() input ---------------------------------------------

@dataclass
class ProductQuery:
    start_url: str
    query: str
    expected_price: Optional[int] = None
    expected_variant: Optional[str] = None
    kind: Literal["product_query"] = "product_query"


@dataclass
class ProductUrl:
    url: str
    kind: Literal["product_url"] = "product_url"


@dataclass
class CartUrl:
    url: str
    kind: Literal["cart_url"] = "cart_url"


CheckoutTarget = Union[ProductQuery, ProductUrl, CartUrl]


@dataclass
class CheckoutConstraints:
    policy: list[ParsedPolicyDocument]
    prefs: VaultPrefs
    approval_ttl_ms: int = 15 * 60 * 1000
    spend_context: Optional[PolicySpendContext] = None
    # SPE-223: when True (default), advance to the payment step so the amount gate
    # sees the FINAL total (incl. shipping/tax). When False, gate on the current
    # checkout total (faster, but the cap is checked against a pre-shipping amount).
    gate_on_final_total: bool = True


@dataclass
class CheckoutInput:
    target: CheckoutTarget
    constraints: CheckoutConstraints
    idempotency_key: str
