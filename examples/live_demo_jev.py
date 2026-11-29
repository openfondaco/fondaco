#!/usr/bin/env python3
"""SAFE live demo of the jev-ultrafast engine through Fondaco's CheckoutEngine.
Drives a guest-checkout merchant to the approval card, then STOPS (no payment, no
PAN). Needs a CDP Chrome on :9222 + .env (TYPESAFE_API_KEY, TEXT_MODEL_*).
Run: PYTHONPATH=. pyspike/.venv/bin/python examples/live_demo_jev.py
"""
import asyncio, os, time
from urllib.parse import urlsplit

from fondaco.checkout.contract import CheckoutConstraints, CheckoutInput, ProductUrl
from fondaco.checkout.engine import CheckoutEngine
from fondaco.driver.jev_driver import JevDriver
from fondaco.policy.parse import parse_policy
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

# Point at any merchant with FONDACO_TARGET=<product url>; allowlist is derived.
TARGET = os.environ.get("FONDACO_TARGET", "https://www.gymshark.com/products/gymshark-sports-bottle-with-straw-bottles-black-ss26")
_host = urlsplit(TARGET).hostname or ""
_base = ".".join(_host.split(".")[-2:])  # registrable domain (good enough for .com)
POLICY = parse_policy({"version": "0.1", "default": "deny", "rules": [
    {"name": "merchant", "can": "buy", "where": {"merchant_domain": [_base, f"**.{_base}"], "currency": "USD", "amount": {"lte": int(os.environ.get("FONDACO_CAP", "50000"))}}}]})
PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada Lovelace", line1="1 Analytical Way", line2="Apt 2", city="New York", state="NY", postal_code="10001", country="United States"),
    contact=ContactPrefs(email="demo@example.com", phone="2025550100"))


async def main():
    drivers = []

    async def factory(allowlist, _t):
        d = JevDriver(allowlist, cdp_url="http://localhost:9222")
        d.init()
        drivers.append(d)
        return d

    engine = CheckoutEngine(factory)
    print(f"[demo] engine=jev-ultrafast. Driving {TARGET}")
    t0 = time.perf_counter()
    res = await engine.checkout(CheckoutInput(target=ProductUrl(url=TARGET), constraints=CheckoutConstraints(policy=[POLICY], prefs=PREFS), idempotency_key="jev-demo-1"))
    dt = time.perf_counter() - t0
    print(f"\n[demo] === RESULT ({dt:.1f}s) ===")
    print(f"[demo] browser on: {drivers[0].current_url() if drivers else '?'}")
    print(f"[demo] status: {res.status} / next_action: {res.next_action}")
    if res.status == "NEEDS_APPROVAL":
        print(f"[demo] APPROVAL CARD -> {res.approval.total} {res.approval.currency} at {res.approval.merchant_domain} ({res.approval.reason})")
        print("[demo] ✅ reached the payment step via jev-ultrafast, no PAN typed.")
    elif res.status == "NEEDS_MANUAL":
        print(f"[demo] NEEDS_MANUAL ({res.reason}): {res.detail}")
    else:
        print(f"[demo] {res.status}: {getattr(res,'reason','')}")


if __name__ == "__main__":
    asyncio.run(main())
