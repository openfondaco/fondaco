"""SPE-221: the orchestrator must never gate on an unverified amount — an
unreadable total pauses to the human (NEEDS_MANUAL) instead of passing a guess."""
from dataclasses import replace

from fondaco.checkout.contract import CheckoutConstraints, CheckoutInput, ProductQuery
from fondaco.checkout.engine import CheckoutEngine
from fondaco.driver.mock_driver import MockBrowserDriver
from fondaco.mock.merchant import happy_path_merchant
from fondaco.policy.parse import parse_policy
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada", line1="1 Way", city="London", postal_code="EC1A 1AA", country="GB"),
    contact=ContactPrefs(email="ada@example.com"),
)
POLICY = parse_policy({"version": "0.1", "default": "deny", "rules": [
    {"name": "mock", "can": "buy", "where": {"merchant_domain": "mock.shop.test", "currency": "USD", "amount": {"lte": 10000}}}]})


async def test_unreadable_total_needs_manual():
    # A merchant whose summary total resolves to 0 (unreadable) must NOT be gated.
    base = happy_path_merchant()
    zero_product = replace(base.products[0], price=0)
    cfg = replace(base, products=[zero_product], extra_charges=0, line_items=None)  # total -> 0

    async def factory(allowlist, target):
        return MockBrowserDriver(cfg, allowlist)

    engine = CheckoutEngine(factory)
    res = await engine.checkout(CheckoutInput(
        target=ProductQuery(start_url="https://mock.shop.test/", query="Blue Widget"),
        constraints=CheckoutConstraints(policy=[POLICY], prefs=PREFS),
        idempotency_key="k"))
    assert res.status == "NEEDS_MANUAL" and res.reason == "total_unreadable"
