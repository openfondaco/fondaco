import pytest

from fondaco.checkout.contract import CartUrl, CheckoutConstraints, CheckoutInput, ProductQuery
from fondaco.checkout.engine import CheckoutEngine, allowlist_from_policy
from fondaco.driver.mock_driver import MockBrowserDriver
from fondaco.mock.merchant import (
    fraud_hold_merchant,
    happy_path_merchant,
    missing_field_merchant,
    unconfirmed_merchant,
    unsupported_stack_merchant,
)
from fondaco.policy.parse import parse_policy
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada Lovelace", line1="1 Analytical Way", city="London", postal_code="EC1A 1AA", country="GB"),
    contact=ContactPrefs(email="ada@example.com"),
)
POLICY = parse_policy(
    {
        "version": "0.1",
        "default": "deny",
        "rules": [{"name": "mock-shop", "can": "buy", "where": {"merchant_domain": "mock.shop.test", "currency": "USD", "amount": {"lte": 10000}}}],
    }
)


def engine_for(config, clock=None):
    drivers = []

    async def factory(allowlist, target):
        d = MockBrowserDriver(config, allowlist)
        drivers.append(d)
        return d

    engine = CheckoutEngine(factory, clock=clock) if clock else CheckoutEngine(factory)
    return engine, drivers


def make_input(target=None, constraints=None, key="key-1"):
    return CheckoutInput(
        target=target or ProductQuery(start_url="https://mock.shop.test/", query="Blue Widget"),
        constraints=constraints or CheckoutConstraints(policy=[POLICY], prefs=PREFS),
        idempotency_key=key,
    )


def test_allowlist_from_policy():
    assert allowlist_from_policy([POLICY]) == ["mock.shop.test"]


# -- SC7 end-to-end -------------------------------------------------------

async def test_happy_path_drive_gate_approval_resume_receipt():
    engine, drivers = engine_for(happy_path_merchant())
    first = await engine.checkout(make_input())
    assert first.status == "NEEDS_APPROVAL"
    assert first.approval.total == 2499 + 500
    assert all(f[0].name != "cardNumber" for f in drivers[0].filled)  # SC4 at flow level
    assert drivers[0].selected_payment_ref == "pm_saved_visa"

    done = await engine.resume_after_approval(first.resume_token)
    assert done.status == "RECEIPT"
    assert done.receipt.settlement_reference == "mock_pi_ok"
    assert drivers[0].closed is True


async def test_unsupported_stack_needs_manual():
    engine, _ = engine_for(unsupported_stack_merchant())
    res = await engine.checkout(make_input())
    assert res.status == "NEEDS_MANUAL" and res.reason == "unsupported_stack"


async def test_missing_field_needs_manual():
    engine, _ = engine_for(missing_field_merchant())
    res = await engine.checkout(make_input())
    assert res.status == "NEEDS_MANUAL" and res.reason == "missing_field"


# -- SC6 settlement != DOM ------------------------------------------------

async def test_unconfirmed_is_failed_retryable():
    engine, _ = engine_for(unconfirmed_merchant())
    first = await engine.checkout(make_input())
    res = await engine.resume_after_approval(first.resume_token)
    assert res.status == "FAILED" and res.retryable is True


async def test_fraud_hold_is_failed_terminal():
    engine, _ = engine_for(fraud_hold_merchant())
    first = await engine.checkout(make_input())
    res = await engine.resume_after_approval(first.resume_token)
    assert res.status == "FAILED" and res.retryable is False


# -- SC3 policy guard -----------------------------------------------------

async def test_amount_over_cap_denied():
    from dataclasses import replace

    engine, _ = engine_for(replace(happy_path_merchant(), extra_charges=20000))
    res = await engine.checkout(make_input())
    assert res.status == "DENIED" and res.next_action == "stop"


async def test_navigation_off_allowlist_denied():
    from dataclasses import replace

    engine, _ = engine_for(replace(happy_path_merchant(), domain="evil.test", start_url="https://evil.test/"))
    res = await engine.checkout(make_input(target=ProductQuery(start_url="https://evil.test/", query="Blue Widget")))
    assert res.status == "DENIED"


# -- SC2 idempotency + resume contract ------------------------------------

async def test_blind_recall_replays_no_second_order():
    engine, drivers = engine_for(happy_path_merchant())
    a = await engine.checkout(make_input())
    b = await engine.checkout(make_input())
    assert b is a or b == a
    assert len(drivers) == 1  # driven exactly once


async def test_needs_approval_not_retryable_resume_advances():
    engine, _ = engine_for(happy_path_merchant())
    first = await engine.checkout(make_input())
    assert first.retryable is False
    done = await engine.resume_after_approval(first.resume_token)
    assert done.status == "RECEIPT"
    replay = await engine.checkout(make_input())
    assert replay.status == "RECEIPT"


async def test_expired_approval_restarts():
    t = {"ms": 1_000_000}

    class Clock:
        def now(self):
            return t["ms"]

    engine, _ = engine_for(happy_path_merchant(), clock=Clock())
    first = await engine.checkout(make_input(constraints=CheckoutConstraints(policy=[POLICY], prefs=PREFS, approval_ttl_ms=5000)))
    t["ms"] += 6000
    res = await engine.resume_after_approval(first.resume_token)
    assert res.status == "EXPIRED" and res.next_action == "restart" and res.retryable is True
