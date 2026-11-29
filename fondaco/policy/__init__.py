"""Vendored copy of Steelyard's buyer policy engine (default-deny), MIT."""
from .evaluate import PolicySpendContext, evaluate_policy
from .glob import domain_matches
from .normalize import normalize_currency, normalize_merchant_domain
from .parse import ParsedPolicyDocument, PolicyError, parse_policy
from .schemas import (
    Allowed,
    ApprovalRequired,
    ApprovalThreshold,
    Decision,
    Denied,
    Merchant,
    Offer,
    PurchaseIntent,
    Rule,
    SpendLimits,
    Where,
)

__all__ = [
    "evaluate_policy",
    "PolicySpendContext",
    "domain_matches",
    "normalize_currency",
    "normalize_merchant_domain",
    "parse_policy",
    "ParsedPolicyDocument",
    "PolicyError",
    "Allowed",
    "Denied",
    "ApprovalRequired",
    "ApprovalThreshold",
    "Decision",
    "Merchant",
    "Offer",
    "PurchaseIntent",
    "Rule",
    "SpendLimits",
    "Where",
]
