"""Core policy domain types (vendored subset of the Steelyard engine, MIT).

Dependency-free dataclasses so the core + tests run without browser-use/mcp/etc.
``offer.categories`` is model-asserted -> advisory only; the safety boundary is
``merchant.domain`` + ``amount`` + the human seeing the card.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional, Union


@dataclass
class AmountPredicate:
    lte: Optional[int] = None
    gte: Optional[int] = None
    between: Optional[tuple[int, int]] = None


@dataclass
class Where:
    merchant_domain: Optional[list[str]] = None
    currency: Optional[list[str]] = None
    amount: Optional[AmountPredicate] = None
    offer_category: Optional[list[str]] = None


@dataclass
class ApprovalThreshold:
    amount: int
    currency: str


@dataclass
class Rule:
    name: str
    effect: Literal["can", "cannot"]
    action: Literal["buy"] = "buy"
    where: Optional[Where] = None
    requires_approval_above: Optional[ApprovalThreshold] = None


@dataclass
class SpendLimits:
    daily: dict[str, int] = field(default_factory=dict)
    weekly: dict[str, int] = field(default_factory=dict)
    monthly: dict[str, int] = field(default_factory=dict)


# Decisions ---------------------------------------------------------------

@dataclass
class Allowed:
    rule: str
    status: Literal["allowed"] = "allowed"


@dataclass
class Denied:
    reason: str
    status: Literal["denied"] = "denied"


@dataclass
class ApprovalRequired:
    threshold: ApprovalThreshold
    matched_rule: str
    status: Literal["approval_required"] = "approval_required"


Decision = Union[Allowed, Denied, ApprovalRequired]


@dataclass
class Merchant:
    domain: str
    declared_domain: Optional[str] = None


@dataclass
class Offer:
    id: str
    title: str
    categories: list[str] = field(default_factory=list)


@dataclass
class PurchaseIntent:
    """Built from the extracted order summary (flow step 6); fed to the
    pre-payment gate (step 7). Amount is in minor units (integer)."""

    merchant: Merchant
    offer: Offer
    amount: int
    currency: str
    intent_id: Optional[str] = None
