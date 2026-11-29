"""SPE-223: gate_on_final_total config controls whether the flow advances to the
payment step (for the final total) before gating."""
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


class SpyDriver(MockBrowserDriver):
    advanced = False

    async def advance_to_final_total(self):
        type(self).advanced = True


async def _run(gate_on_final_total):
    SpyDriver.advanced = False

    async def factory(allowlist, target):
        return SpyDriver(happy_path_merchant(), allowlist)

    engine = CheckoutEngine(factory)
    await engine.checkout(CheckoutInput(
        target=ProductQuery(start_url="https://mock.shop.test/", query="Blue Widget"),
        constraints=CheckoutConstraints(policy=[POLICY], prefs=PREFS, gate_on_final_total=gate_on_final_total),
        idempotency_key="k"))
    return SpyDriver.advanced


async def test_default_advances_to_final_total():
    assert CheckoutConstraints(policy=[POLICY], prefs=PREFS).gate_on_final_total is True
    assert await _run(True) is True


async def test_config_off_skips_advance():
    assert await _run(False) is False
