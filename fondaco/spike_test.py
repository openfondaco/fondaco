import pytest

from fondaco.checkout.contract import CheckoutConstraints
from fondaco.checkout.engine import CheckoutEngine
from fondaco.driver.mock_driver import MockBrowserDriver
from fondaco.mock.merchant import happy_path_merchant
from fondaco.policy.parse import parse_policy
from fondaco.spike import run_spike
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada", line1="1 Way", city="London", postal_code="EC1A 1AA", country="GB"),
    contact=ContactPrefs(email="ada@example.com"),
)
POLICY = parse_policy(
    {"version": "0.1", "default": "deny", "rules": [{"name": "mock", "can": "buy", "where": {"merchant_domain": "mock.shop.test", "currency": "USD", "amount": {"lte": 10000}}}]}
)


async def test_spike_runner_mock_reaches_receipt():
    async def factory(allowlist, target):
        return MockBrowserDriver(happy_path_merchant(), allowlist)

    engine = CheckoutEngine(factory)
    logs = []

    async def approved():
        return None

    report = await run_spike(
        "https://mock.shop.test/",
        CheckoutConstraints(policy=[POLICY], prefs=PREFS),
        query="Blue Widget",
        engine=engine,
        wait_for_human=approved,
        log=logs.append,
    )

    assert report.q1_reached_order_placed is True
    assert report.no_pan_typed is True
    assert report.result.status == "RECEIPT"
    assert any("APPROVAL CARD" in line for line in logs)
