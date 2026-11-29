"""Dependency-free policy validator (replaces the TS zod+yaml parser).

Accepts a plain dict (from JSON, or a YAML load at the CLI edge) and validates it
into a ParsedPolicyDocument. Same shape + rule semantics as the Steelyard
original: version "0.1", default-deny, can/cannot rules, where/limits.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .normalize import normalize_currency
from .schemas import AmountPredicate, ApprovalThreshold, Rule, SpendLimits, Where


class PolicyError(ValueError):
    pass


@dataclass
class ParsedPolicyDocument:
    path: str
    default: str  # "deny" | "allow"
    rules: list[Rule] = field(default_factory=list)
    limits: SpendLimits = field(default_factory=SpendLimits)


def parse_policy(raw: Any, path: str = "<policy>") -> ParsedPolicyDocument:
    def fail(msg: str) -> "None":
        raise PolicyError(f"{path}: {msg}")

    if not isinstance(raw, dict):
        fail("policy must be a mapping")
    if raw.get("version") != "0.1":
        fail('unsupported policy version (expected "0.1")')
    default = raw.get("default")
    if default not in ("deny", "allow"):
        fail('default must be "deny" or "allow"')

    raw_rules = raw.get("rules", [])
    if not isinstance(raw_rules, list):
        fail("rules must be a list")
    rules = [_parse_rule(r, f"{path}:rules/{i}", fail) for i, r in enumerate(raw_rules)]

    limits = _parse_limits(raw.get("limits"), fail)
    return ParsedPolicyDocument(path=path, default=default, rules=rules, limits=limits)


def _parse_rule(raw: Any, where: str, fail) -> Rule:
    if not isinstance(raw, dict):
        fail(f"{where}: rule must be a mapping")
    name = raw.get("name")
    if not isinstance(name, str) or not name:
        fail(f"{where}: rule.name is required")
    has_can = "can" in raw
    has_cannot = "cannot" in raw
    if has_can == has_cannot:
        fail(f"{where}: exactly one of can or cannot is required")
    if has_can and raw.get("can") != "buy":
        fail(f'{where}: can must be "buy"')
    if has_cannot and raw.get("cannot") != "buy":
        fail(f'{where}: cannot must be "buy"')

    rule = Rule(name=name, effect="cannot" if has_cannot else "can", action="buy")
    if "where" in raw and raw["where"] is not None:
        rule.where = _parse_where(raw["where"], where, fail)
    if "requires_approval_above" in raw and raw["requires_approval_above"] is not None:
        t = raw["requires_approval_above"]
        if not isinstance(t, dict) or not _non_neg_int(t.get("amount")) or not isinstance(t.get("currency"), str):
            fail(f"{where}: requires_approval_above needs {{ amount, currency }}")
        rule.requires_approval_above = ApprovalThreshold(amount=t["amount"], currency=normalize_currency(t["currency"]))
    return rule


def _parse_where(raw: Any, where: str, fail) -> Where:
    if not isinstance(raw, dict):
        fail(f"{where}: where must be a mapping")
    out = Where()
    if "merchant_domain" in raw:
        out.merchant_domain = _as_str_list(raw["merchant_domain"], f"{where}.merchant_domain", fail)
    if "offer_category" in raw:
        out.offer_category = _as_str_list(raw["offer_category"], f"{where}.offer_category", fail)
    if "currency" in raw:
        cur = _as_str_list(raw["currency"], f"{where}.currency", fail)
        out.currency = [normalize_currency(c) for c in cur]
    if "amount" in raw:
        if "currency" not in raw:
            fail(f"{where}: where.amount requires where.currency")
        out.amount = _parse_amount(raw["amount"], f"{where}.amount", fail)
    return out


def _parse_amount(raw: Any, where: str, fail) -> AmountPredicate:
    if not isinstance(raw, dict):
        fail(f"{where} must be a mapping")
    out = AmountPredicate()
    if "lte" in raw:
        if not _non_neg_int(raw["lte"]):
            fail(f"{where}.lte must be a non-negative integer")
        out.lte = raw["lte"]
    if "gte" in raw:
        if not _non_neg_int(raw["gte"]):
            fail(f"{where}.gte must be a non-negative integer")
        out.gte = raw["gte"]
    if "between" in raw:
        b = raw["between"]
        if not isinstance(b, (list, tuple)) or len(b) != 2 or not _non_neg_int(b[0]) or not _non_neg_int(b[1]):
            fail(f"{where}.between must be [int, int]")
        out.between = (b[0], b[1])
    return out


def _parse_limits(raw: Any, fail) -> SpendLimits:
    out = SpendLimits()
    if raw is None:
        return out
    if not isinstance(raw, dict):
        fail("limits must be a mapping")
    for window in ("daily", "weekly", "monthly"):
        values = raw.get(window)
        if values is None:
            continue
        if not isinstance(values, dict):
            fail(f"limits.{window} must be a mapping of currency -> amount")
        entry: dict[str, int] = {}
        for currency, amount in values.items():
            if not _non_neg_int(amount):
                fail(f"limits.{window}.{currency} must be a non-negative integer")
            entry[normalize_currency(currency)] = amount
        setattr(out, window, entry)
    return out


def _as_str_list(value: Any, where: str, fail) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    fail(f"{where} must be a string or list of strings")
    return []


def _non_neg_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
