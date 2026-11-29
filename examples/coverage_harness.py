#!/usr/bin/env python3
"""Checkout coverage harness (SPE-229).

Drives `goto_checkout` against a list of merchant product URLs and reports, per
site, the outcome (reached-checkout / stalled / denied / error) and — when
stalled — the specific failure mode, so we fix the *common* failure classes
generically instead of chasing merchants one at a time (see SPE-228 / Allbirds).

SAFE by construction: each run stops at the approval/manual card. No payment is
ever made and no PAN is typed (the engine's invariants hold).

Needs a CDP Chrome on :9222 and a .env with TYPESAFE_API_KEY + TEXT_MODEL_*.

Merchant list, in priority order:
  1. FONDACO_MERCHANTS="url1,url2,..." (comma-separated), or
  2. a file path in FONDACO_MERCHANTS_FILE (one URL per line, # comments ok), or
  3. the built-in default list below.

Run:
  PYTHONPATH=. pyspike/.venv/bin/python examples/coverage_harness.py
  FONDACO_CAP=50000 FONDACO_MERCHANTS_FILE=merchants.txt PYTHONPATH=. \
    pyspike/.venv/bin/python examples/coverage_harness.py
"""
import asyncio
import json
import os
import time
from urllib.parse import urlsplit

from fondaco.checkout.contract import CheckoutConstraints, CheckoutInput, ProductUrl
from fondaco.checkout.engine import CheckoutEngine
from fondaco.driver.coverage import DomProbe, classify, summarize
from fondaco.driver.jev_driver import JevDriver
from fondaco.policy.parse import parse_policy
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

DEFAULT_MERCHANTS = [
    "https://www.gymshark.com/products/gymshark-sports-bottle-with-straw-bottles-black-ss26",
    "https://www.allbirds.com/products/mens-cruiser-canvas",
]

PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada Lovelace", line1="1 Analytical Way", line2="Apt 2",
                           city="New York", state="NY", postal_code="10001", country="United States"),
    contact=ContactPrefs(email="demo@example.com", phone="2025550100"))
CAP = int(os.environ.get("FONDACO_CAP", "50000"))


def load_merchants() -> list[str]:
    raw = os.environ.get("FONDACO_MERCHANTS")
    if raw:
        return [u.strip() for u in raw.split(",") if u.strip()]
    path = os.environ.get("FONDACO_MERCHANTS_FILE")
    if path and os.path.exists(path):
        with open(path) as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    return DEFAULT_MERCHANTS


def policy_for(target: str):
    base = ".".join((urlsplit(target).hostname or "").split(".")[-2:])
    return parse_policy({"version": "0.1", "default": "deny", "rules": [
        {"name": "merchant", "can": "buy", "where": {
            "merchant_domain": [base, f"**.{base}"], "currency": "USD",
            "amount": {"lte": CAP}}}]})


async def run_one(target: str):
    drivers: list[JevDriver] = []

    async def factory(allowlist, _t):
        d = JevDriver(allowlist, cdp_url="http://localhost:9222")
        d.init()
        drivers.append(d)
        return d

    engine = CheckoutEngine(factory)
    t0 = time.perf_counter()
    status = reason = ""
    error = ""
    probe = DomProbe(url=target)
    model_calls = 0
    try:
        res = await engine.checkout(CheckoutInput(
            target=ProductUrl(url=target),
            constraints=CheckoutConstraints(policy=[policy_for(target)], prefs=PREFS),
            idempotency_key=f"coverage-{urlsplit(target).hostname}"))
        status = res.status
        reason = getattr(res, "reason", "") or getattr(res, "detail", "") or ""
        if drivers:
            raw = drivers[0].probe_coverage()
            if raw:
                probe = DomProbe(**{k: raw.get(k, getattr(DomProbe(), k)) for k in
                                    ("url", "add_to_cart_total", "add_to_cart_visible",
                                     "has_unselected_variant", "payment_signal")})
            else:
                probe.url = drivers[0].current_url()
            model_calls = drivers[0].model_calls()
    except Exception as e:  # noqa: BLE001 — we want every merchant classified, never crash the sweep
        error = f"{type(e).__name__}: {e}"
        if drivers:
            try:
                probe.url = drivers[0].current_url()
            except Exception:
                pass
    finally:
        for d in drivers:
            try:
                await d.close()
            except Exception:
                pass
    secs = time.perf_counter() - t0
    return classify(target, status, reason, probe, seconds=secs, model_calls=model_calls, error=error)


async def main():
    merchants = load_merchants()
    print(f"[coverage] {len(merchants)} merchant(s), cap={CAP} minor units. SAFE: stops at approval, no payment.\n")
    records = []
    for i, target in enumerate(merchants, 1):
        print(f"[coverage] ({i}/{len(merchants)}) {target}")
        rec = await run_one(target)
        tag = rec.failure_mode or rec.status
        print(f"           -> {rec.outcome} [{tag}] {rec.seconds:.1f}s, {rec.model_calls} model calls"
              + (f"  err={rec.error}" if rec.error else ""))
        records.append(rec)

    summ = summarize(records)
    print("\n" + "=" * 72)
    print(f"COMPLETION RATE: {summ['reached']}/{summ['n']} = {summ['completion_rate'] * 100:.0f}%")
    print(f"outcomes:       {summ['by_outcome']}")
    print(f"failure modes:  {summ['by_failure_mode'] or '(none)'}")
    print("=" * 72)
    print("\nper-merchant:")
    for r in records:
        print(f"  {r.outcome:16} {(r.failure_mode or r.status):22} {urlsplit(r.target).hostname}")

    out = os.environ.get("FONDACO_COVERAGE_OUT", "/tmp/fondaco-coverage.json")
    with open(out, "w") as f:
        json.dump({"summary": summ, "records": [r.as_row() for r in records]}, f, indent=2)
    print(f"\n[coverage] JSON written to {out}")


if __name__ == "__main__":
    asyncio.run(main())
