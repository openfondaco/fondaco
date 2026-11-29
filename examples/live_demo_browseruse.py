#!/usr/bin/env python3
"""SAFE live demo of the Python-native, in-process browser-use engine.

Drives a guest-checkout merchant to the approval card, then STOPS — no payment,
no card typed. Proves the migration (in-process, no sidecar) + SPE-210 (collapsed
flow). Run: PYTHONPATH=. pyspike/.venv/bin/python examples/live_demo_browseruse.py
"""
import asyncio

from fondaco.checkout.contract import CheckoutConstraints, CheckoutInput, ProductUrl
from fondaco.checkout.engine import CheckoutEngine
from fondaco.driver.browseruse_driver import BrowserUseDriver
from fondaco.policy.parse import parse_policy
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

TARGET = "https://www.gymshark.com/products/gymshark-sports-bottle-with-straw-bottles-black-ss26"

POLICY = parse_policy(
    {
        "version": "0.1",
        "default": "deny",
        "rules": [{"name": "gymshark", "can": "buy", "where": {"merchant_domain": ["gymshark.com", "**.gymshark.com"], "currency": "USD", "amount": {"lte": 5000}}}],
    }
)
PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada Lovelace", line1="1 Analytical Way", city="New York", state="NY", postal_code="10001", country="United States"),
    contact=ContactPrefs(email="demo@example.com", phone="2025550100"),
)


async def main() -> None:
    open_drivers = []

    async def factory(allowlist, _target):
        d = BrowserUseDriver(allowlist, headless=False)
        await d.init()
        real_close = d.close
        d.close = lambda: asyncio.sleep(0)  # keep window open during the demo
        d._real_close = real_close
        open_drivers.append(d)
        return d

    engine = CheckoutEngine(factory)
    print(f"[demo] engine=browseruse (in-process, collapsed). Driving {TARGET}")
    print("[demo] stops at the approval card — no payment, no card typed.\n")

    res = await engine.checkout(CheckoutInput(target=ProductUrl(url=TARGET), constraints=CheckoutConstraints(policy=[POLICY], prefs=PREFS), idempotency_key="live-demo-1"))

    print("\n[demo] === RESULT ===")
    print(f"[demo] browser is now on: {open_drivers[0].current_url() if open_drivers else '(unknown)'}")
    print(f"[demo] status: {res.status} / next_action: {res.next_action}")
    if res.status == "NEEDS_APPROVAL":
        print(f"[demo] APPROVAL CARD -> {res.approval.total} {res.approval.currency} at {res.approval.merchant_domain} ({res.approval.reason})")
        print("[demo] reached the payment step via the native in-process engine, no PAN typed.")
    elif res.status == "NEEDS_MANUAL":
        print(f"[demo] NEEDS_MANUAL ({res.reason}): {res.detail}")
    elif res.status in ("DENIED", "FAILED"):
        print(f"[demo] {res.status}: {getattr(res, 'reason', '')}")

    print("\n[demo] leaving the browser open for 4 minutes…")
    await asyncio.sleep(240)
    for d in open_drivers:
        await d._real_close()


if __name__ == "__main__":
    asyncio.run(main())
