"""Default-deny policy evaluation over a PurchaseIntent (vendored, MIT).

Pure except the optional spend context the caller injects for ledger caps. Async
to mirror the TS engine and because the real spend context reads the vault ledger.
"""
from __future__ import annotations

import dataclasses
from typing import Optional, Protocol

from .glob import domain_matches
from .normalize import normalize_currency, normalize_merchant_domain
from .parse import ParsedPolicyDocument
from .schemas import (
    Allowed,
    ApprovalRequired,
    Decision,
    Denied,
    PurchaseIntent,
    Rule,
    SpendLimits,
)


class PolicySpendContext(Protocol):
    async def spend_in_window(self, window: str, currency: str) -> tuple[int, int]:
        """Return (pending, captured) spend in the window for the currency."""
        ...


async def evaluate_policy(
    documents: list[ParsedPolicyDocument],
    intent: PurchaseIntent,
    vault: Optional[PolicySpendContext] = None,
) -> Decision:
    intent = _normalize_intent(intent)
    limits = _merge_limits([d.limits for d in documents])
    if _has_limits(limits):
        if vault is None:
            return Denied(reason="spend_limits_require_vault")
        limit_decision = await _evaluate_limits(limits, intent, vault)
        if limit_decision is not None:
            return limit_decision

    cannot = [r for d in documents for r in d.rules if r.effect == "cannot"]
    project_can = [r for r in (documents[0].rules if documents else []) if r.effect == "can"]
    global_can = [r for d in documents[1:] for r in d.rules if r.effect == "can"]

    for rule in cannot:
        if _matches_rule(rule, intent):
            return Denied(reason=f"blocked by rule '{rule.name}'")
    for rule in [*project_can, *global_can]:
        if _matches_rule(rule, intent):
            return _allowed_decision(rule, intent)
    return _default_decision(documents)


def _normalize_intent(intent: PurchaseIntent) -> PurchaseIntent:
    merchant = dataclasses.replace(intent.merchant, domain=normalize_merchant_domain(intent.merchant.domain))
    return dataclasses.replace(intent, merchant=merchant, currency=normalize_currency(intent.currency))


def _matches_rule(rule: Rule, intent: PurchaseIntent) -> bool:
    where = rule.where
    if where is None:
        return True
    if where.merchant_domain and not any(domain_matches(p, intent.merchant.domain) for p in where.merchant_domain):
        return False
    if where.currency and intent.currency not in [normalize_currency(c) for c in where.currency]:
        return False
    if where.offer_category and not any(c in intent.offer.categories for c in where.offer_category):
        return False
    if where.amount:
        a = intent.amount
        if where.amount.lte is not None and a > where.amount.lte:
            return False
        if where.amount.gte is not None and a < where.amount.gte:
            return False
        if where.amount.between is not None and (a < where.amount.between[0] or a > where.amount.between[1]):
            return False
    return True


def _allowed_decision(rule: Rule, intent: PurchaseIntent) -> Decision:
    t = rule.requires_approval_above
    if t and normalize_currency(t.currency) == intent.currency and intent.amount > t.amount:
        return ApprovalRequired(threshold=t, matched_rule=rule.name)
    return Allowed(rule=rule.name)


def _default_decision(documents: list[ParsedPolicyDocument]) -> Decision:
    project_default = documents[0].default if documents else "deny"
    if project_default == "allow":
        return Allowed(rule="default")
    return Denied(reason="default deny")


def _merge_limits(limits_list: list[SpendLimits]) -> SpendLimits:
    merged = SpendLimits()
    for window in ("daily", "weekly", "monthly"):
        entries: dict[str, int] = {}
        for limit in limits_list:
            for currency, amount in getattr(limit, window).items():
                c = normalize_currency(currency)
                entries[c] = min(entries.get(c, amount), amount)
        if entries:
            setattr(merged, window, entries)
    return merged


def _has_limits(limits: SpendLimits) -> bool:
    return any(any(v > 0 for v in getattr(limits, w).values()) for w in ("daily", "weekly", "monthly"))


async def _evaluate_limits(limits: SpendLimits, intent: PurchaseIntent, vault: PolicySpendContext) -> Optional[Decision]:
    for window in ("daily", "weekly", "monthly"):
        cap = getattr(limits, window).get(intent.currency)
        if cap is None:
            continue
        pending, captured = await vault.spend_in_window(window, intent.currency)
        if pending + captured + intent.amount > cap:
            return Denied(reason=f"{window}_limit_exceeded")
    return None
