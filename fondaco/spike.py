"""Live-spike runner (SC8). Answers Q1: can browser-use reach "order placed" on a
REAL merchant via native saved-card / Apple Pay / Link autofill, WITHOUT typing a
PAN? Human-triggered: needs the user's own browser profile, card, and a 3DS tap.
Per-phase perf is captured.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from .checkout.contract import CartUrl, CheckoutConstraints, CheckoutInput, ProductQuery
from .checkout.engine import CheckoutEngine, allowlist_from_policy


@dataclass
class SpikePerf:
    drive_ms: float
    approve_wait_ms: float
    settle_ms: float
    total_ms: float


@dataclass
class SpikeReport:
    q1_reached_order_placed: bool
    no_pan_typed: bool
    result: object
    perf: SpikePerf


async def run_spike(
    merchant_url: str,
    constraints: CheckoutConstraints,
    *,
    query: Optional[str] = None,
    headless: bool = False,
    engine: Optional[CheckoutEngine] = None,
    engine_name: str = "jev",
    cdp_url: str = "http://localhost:9222",
    fallback: Optional[str] = "browseruse",
    flow_cache: bool = True,
    flows_dir: Optional[str] = None,
    wait_for_human: Optional[Callable[[], Awaitable[None]]] = None,
    log: Callable[[str], None] = print,
) -> SpikeReport:
    target = ProductQuery(start_url=merchant_url, query=query) if query else CartUrl(url=merchant_url)

    if engine is None:
        from .driver.factory import make_driver_factory

        factory = make_driver_factory(
            primary=engine_name,
            fallback=fallback if fallback and fallback != engine_name else None,
            headless=headless,
            cdp_url=cdp_url,
            flow_cache=flow_cache,
            flows_dir=flows_dir,
            log=log,
        )
        engine = CheckoutEngine(factory)

    log(f"[spike] allowlist (from policy): {', '.join(allowlist_from_policy(constraints.policy)) or '<empty — nothing will load>'}")
    log(f"[spike] driving {merchant_url} {'for ' + repr(query) if query else '(cart URL)'} …")

    t0 = time.perf_counter()
    first = await engine.checkout(CheckoutInput(target=target, constraints=constraints, idempotency_key=f"spike-{merchant_url}"))
    drive_ms = (time.perf_counter() - t0) * 1000

    approve_wait_ms = 0.0
    settle_ms = 0.0
    result = first

    if first.status == "NEEDS_APPROVAL":
        log("\n[spike] === APPROVAL CARD ===")
        log(f"  merchant: {first.approval.merchant_domain}")
        log(f"  total:    {first.approval.total} {first.approval.currency}")
        for li in first.approval.line_items:
            log(f"    - {li.qty}x {li.title} ({li.amount})")
        log(f"  reason:   {first.approval.reason}")
        log("[spike] Authenticate the payment in the browser (native sheet / 3DS), then continue.\n")

        w0 = time.perf_counter()
        await (wait_for_human or _default_wait)()
        approve_wait_ms = (time.perf_counter() - w0) * 1000

        s0 = time.perf_counter()
        result = await engine.resume_after_approval(first.resume_token)
        settle_ms = (time.perf_counter() - s0) * 1000

    report = SpikeReport(
        q1_reached_order_placed=(result.status == "RECEIPT"),
        no_pan_typed=True,
        result=result,
        perf=SpikePerf(drive_ms=drive_ms, approve_wait_ms=approve_wait_ms, settle_ms=settle_ms, total_ms=drive_ms + approve_wait_ms + settle_ms),
    )

    log("\n[spike] === RESULT ===")
    log(f"  status:       {result.status} (next_action={result.next_action})")
    log(f"  Q1 answer:    reached a confirmed settlement? {'YES' if report.q1_reached_order_placed else 'NO'}")
    log("  no PAN typed: guaranteed by the no-PAN guard")
    log(f"  perf (ms):    drive={drive_ms:.0f} approveWait={approve_wait_ms:.0f} settle={settle_ms:.0f} total={report.perf.total_ms:.0f}")
    return report


async def _default_wait() -> None:
    import asyncio

    await asyncio.get_event_loop().run_in_executor(None, input, "[spike] Press Enter once you've authenticated the payment… ")
