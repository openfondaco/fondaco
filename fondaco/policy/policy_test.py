import pytest

from fondaco.policy import (
    Allowed,
    ApprovalRequired,
    Denied,
    Merchant,
    Offer,
    PolicyError,
    PurchaseIntent,
    evaluate_policy,
    parse_policy,
)


def intent(**over) -> PurchaseIntent:
    base = dict(
        merchant=Merchant(domain="shop.example.com"),
        offer=Offer(id="sku-1", title="Thing", categories=["gadget"]),
        amount=2500,
        currency="USD",
    )
    base.update(over)
    return PurchaseIntent(**base)


# -- parse_policy ---------------------------------------------------------

def test_parses_minimal_default_deny():
    doc = parse_policy({"version": "0.1", "default": "deny"})
    assert doc.default == "deny"
    assert doc.rules == []


def test_parses_rules_normalizing_currency():
    doc = parse_policy(
        {
            "version": "0.1",
            "default": "deny",
            "rules": [{"name": "allow-shop", "can": "buy", "where": {"merchant_domain": "*.example.com", "currency": "usd", "amount": {"lte": 5000}}}],
        }
    )
    assert doc.rules[0].effect == "can"
    assert doc.rules[0].where.currency == ["USD"]


def test_rejects_unsupported_version():
    with pytest.raises(PolicyError, match="unsupported policy version"):
        parse_policy({"version": "9", "default": "deny"})


def test_rejects_can_and_cannot():
    with pytest.raises(PolicyError, match="exactly one of can or cannot"):
        parse_policy({"version": "0.1", "default": "deny", "rules": [{"name": "x", "can": "buy", "cannot": "buy"}]})


def test_rejects_amount_without_currency():
    with pytest.raises(PolicyError, match="where.amount requires where.currency"):
        parse_policy({"version": "0.1", "default": "deny", "rules": [{"name": "x", "can": "buy", "where": {"amount": {"lte": 100}}}]})


# -- evaluate_policy ------------------------------------------------------

def _allow_doc():
    return parse_policy(
        {
            "version": "0.1",
            "default": "deny",
            "rules": [{"name": "shop", "can": "buy", "where": {"merchant_domain": "*.example.com", "currency": "USD", "amount": {"lte": 5000}}}],
        }
    )


async def test_default_deny_no_rule():
    doc = parse_policy({"version": "0.1", "default": "deny"})
    res = await evaluate_policy([doc], intent())
    assert isinstance(res, Denied) and res.reason == "default deny"


async def test_allows_matching_rule():
    res = await evaluate_policy([_allow_doc()], intent())
    assert isinstance(res, Allowed) and res.rule == "shop"


async def test_denies_domain_outside_allowlist():
    res = await evaluate_policy([_allow_doc()], intent(merchant=Merchant(domain="evil.test")))
    assert isinstance(res, Denied)


async def test_denies_amount_over_cap():
    res = await evaluate_policy([_allow_doc()], intent(amount=99999))
    assert isinstance(res, Denied)


async def test_cannot_overrides_can():
    doc = parse_policy(
        {
            "version": "0.1",
            "default": "deny",
            "rules": [
                {"name": "block-weapons", "cannot": "buy", "where": {"offer_category": "weapon"}},
                {"name": "shop", "can": "buy", "where": {"merchant_domain": "*.example.com", "currency": "USD", "amount": {"lte": 5000}}},
            ],
        }
    )
    res = await evaluate_policy([doc], intent(offer=Offer(id="x", title="knife", categories=["weapon"])))
    assert isinstance(res, Denied) and "block-weapons" in res.reason


async def test_approval_required_above_threshold():
    doc = parse_policy(
        {
            "version": "0.1",
            "default": "deny",
            "rules": [
                {
                    "name": "shop",
                    "can": "buy",
                    "where": {"merchant_domain": "*.example.com", "currency": "USD", "amount": {"lte": 100000}},
                    "requires_approval_above": {"amount": 5000, "currency": "USD"},
                }
            ],
        }
    )
    res = await evaluate_policy([doc], intent(amount=6000))
    assert isinstance(res, ApprovalRequired)


async def test_limits_without_vault_denied():
    doc = parse_policy({"version": "0.1", "default": "allow", "limits": {"daily": {"USD": 10000}}})
    res = await evaluate_policy([doc], intent())
    assert isinstance(res, Denied) and res.reason == "spend_limits_require_vault"


async def test_limit_window_enforced():
    doc = parse_policy({"version": "0.1", "default": "allow", "limits": {"daily": {"USD": 10000}}})

    class Vault:
        async def spend_in_window(self, window, currency):
            return (8000, 0)

    res = await evaluate_policy([doc], intent(amount=5000), vault=Vault())
    assert isinstance(res, Denied) and res.reason == "daily_limit_exceeded"
