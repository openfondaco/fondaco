"""Coverage classification (SPE-229).

Maps a finished `goto_checkout` run — its CheckoutResult plus a cheap, key-free
DOM probe of the page the driver ended on — into a coarse *outcome* and, when the
run stalled, a specific *failure mode*. The point is to turn long-tail merchant
coverage into a measured number (completion rate) and a frequency ranking of
failure classes, so we fix the common ones generically instead of chasing sites
one at a time (see SPE-228 / Allbirds).

This module is pure and unit-tested with no live calls. The live harness
(examples/coverage_harness.py) supplies the DOM probe via `evaluate`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Coarse outcome buckets.
OUTCOME_REACHED = "reached-checkout"   # got to the payment/approval step (success)
OUTCOME_STALLED = "stalled"            # never reached checkout (the interesting case)
OUTCOME_DENIED = "denied"              # policy said no (working as intended)
OUTCOME_ERROR = "error"               # crashed / transient failure

# Failure modes for a stalled run, each pointing at a generic fix.
FM_HIDDEN_ADD_TO_CART = "hidden-add-to-cart"       # button in DOM but offsetParent null
FM_NO_ADD_TO_CART = "no-add-to-cart-action"        # no add-to-cart anywhere we can see
FM_SIZE_PICKER = "size-picker"                     # a variant/size must be chosen first
FM_STALLED_ON_PRODUCT = "stalled-on-product"       # never left the product page at all
FM_NAV_BLOCKED = "nav-blocked"                      # allowlist guard tripped
FM_TOTAL_UNREADABLE = "total-unreadable"           # reached a page but total didn't parse
FM_UNSUPPORTED_STACK = "unsupported-stack"         # no native payment method found
FM_UNKNOWN = "unknown"


@dataclass
class DomProbe:
    """Cheap, key-free snapshot of the page the driver ended on. All fields are
    best-effort; the live harness fills them from a single `evaluate` call."""
    url: str = ""
    # add-to-cart buttons found in the DOM, with visibility
    add_to_cart_total: int = 0
    add_to_cart_visible: int = 0
    # a variant/size selector present and nothing selected yet
    has_unselected_variant: bool = False
    # any payment-method signal visible (wallet button / card form / saved card)
    payment_signal: bool = False


@dataclass
class CoverageRecord:
    target: str
    outcome: str
    failure_mode: Optional[str] = None
    status: str = ""            # the CheckoutResult.status
    reason: str = ""            # result reason/detail, for the table
    final_url: str = ""
    seconds: float = 0.0
    model_calls: int = 0
    error: str = ""
    probe: Optional["DomProbe"] = None  # the DOM snapshot the classification used

    def as_row(self) -> dict:
        p = self.probe or DomProbe()
        return {
            "target": self.target, "outcome": self.outcome,
            "failure_mode": self.failure_mode or "", "status": self.status,
            "reason": self.reason, "final_url": self.final_url,
            "seconds": round(self.seconds, 1), "model_calls": self.model_calls,
            # raw probe signals, so a failure-mode call is always explainable
            "add_to_cart_total": p.add_to_cart_total, "add_to_cart_visible": p.add_to_cart_visible,
            "has_unselected_variant": p.has_unselected_variant, "payment_signal": p.payment_signal,
        }


def _is_product_url(url: str) -> bool:
    """A product-detail page, not a cart/checkout page. If the run ended here the
    add-to-cart never completed, regardless of what reason the engine emitted."""
    u = (url or "").lower()
    if "/checkout" in u or "/checkouts" in u or "/cart" in u:
        return False
    return "/product" in u  # covers /product/ and /products/


def classify_failure_mode(reason: str, probe: DomProbe) -> str:
    """Given the manual/denied reason and a DOM probe of the stalled page, name the
    most specific failure class. Order matters: most actionable first."""
    reason = (reason or "").lower()
    if "nav" in reason or "blocked" in reason or "allowlist" in reason:
        return FM_NAV_BLOCKED
    # add-to-cart buttons exist in the DOM but none are visible -> the jev
    # action space can't reach them (the Allbirds case).
    if probe.add_to_cart_total > 0 and probe.add_to_cart_visible == 0:
        return FM_HIDDEN_ADD_TO_CART
    # a size/variant must be chosen before add-to-cart activates.
    if probe.has_unselected_variant and probe.add_to_cart_visible == 0:
        return FM_SIZE_PICKER
    # still on the product page: add-to-cart never completed. This OVERRIDES the
    # engine's reason — e.g. "unsupported_stack" here really means the product
    # price was mistaken for a checkout total and no wallet exists on the PDP.
    if _is_product_url(probe.url):
        return FM_STALLED_ON_PRODUCT
    # we did reach a checkout-ish page (payment signal present) but something
    # downstream failed.
    if probe.payment_signal:
        if "total" in reason:
            return FM_TOTAL_UNREADABLE
        if "unsupported" in reason or "payment" in reason:
            return FM_UNSUPPORTED_STACK
    if "total" in reason:
        return FM_TOTAL_UNREADABLE
    if "unsupported" in reason or "payment" in reason:
        return FM_UNSUPPORTED_STACK
    # no add-to-cart button anywhere we can see.
    if probe.add_to_cart_total == 0:
        return FM_NO_ADD_TO_CART
    return FM_UNKNOWN


def classify(target: str, status: str, reason: str, probe: DomProbe,
             seconds: float = 0.0, model_calls: int = 0, error: str = "") -> CoverageRecord:
    """Map a finished run into a CoverageRecord. `status` is the CheckoutResult
    status string; NEEDS_APPROVAL means we reached the payment step (success for
    coverage purposes — a human would authenticate from there)."""
    rec = CoverageRecord(target=target, outcome=OUTCOME_ERROR, status=status,
                         reason=reason, final_url=probe.url, seconds=seconds,
                         model_calls=model_calls, error=error, probe=probe)
    if error:
        rec.outcome = OUTCOME_ERROR
        return rec
    if status == "NEEDS_APPROVAL":
        rec.outcome = OUTCOME_REACHED
        return rec
    if status == "RECEIPT":
        # Shouldn't happen in a safe harness (we never pay), but treat as reached.
        rec.outcome = OUTCOME_REACHED
        return rec
    if status == "DENIED":
        rec.outcome = OUTCOME_DENIED
        return rec
    if status in ("FAILED", "EXPIRED"):
        rec.outcome = OUTCOME_ERROR
        return rec
    # NEEDS_MANUAL (or anything else): the interesting stall case.
    rec.outcome = OUTCOME_STALLED
    rec.failure_mode = classify_failure_mode(reason, probe)
    return rec


def summarize(records: list[CoverageRecord]) -> dict:
    """Aggregate: completion rate + failure-mode frequency, most common first."""
    n = len(records)
    reached = sum(1 for r in records if r.outcome == OUTCOME_REACHED)
    by_outcome: dict[str, int] = {}
    by_failure: dict[str, int] = {}
    for r in records:
        by_outcome[r.outcome] = by_outcome.get(r.outcome, 0) + 1
        if r.failure_mode:
            by_failure[r.failure_mode] = by_failure.get(r.failure_mode, 0) + 1
    return {
        "n": n,
        "reached": reached,
        "completion_rate": round(reached / n, 3) if n else 0.0,
        "by_outcome": dict(sorted(by_outcome.items(), key=lambda kv: -kv[1])),
        "by_failure_mode": dict(sorted(by_failure.items(), key=lambda kv: -kv[1])),
    }


# DOM probe run on the page the driver ended on. Key-free, read-only, never reads
# a card value. Mirrors the detection used in jev_driver / payment_extract.
PROBE_JS = r"""
(() => {
  const vis = (el) => !!(el.offsetParent !== null || el.getClientRects().length);
  const atc = [...document.querySelectorAll('button,[role=button],input[type=submit],a')]
    .filter(e => /add to (cart|bag|basket)|add to tote/i.test((e.textContent || e.value || e.getAttribute('aria-label') || '')));
  const variantSel = [...document.querySelectorAll('select,[role=listbox],fieldset,[data-variant],[class*="size" i],[class*="variant" i]')];
  const hasUnselectedVariant = variantSel.some(s => {
    if (s.tagName === 'SELECT') return !s.value || /select|choose|size/i.test(s.options[s.selectedIndex]?.text || '');
    return /select (a )?size|choose (a )?size|select (a )?option/i.test(s.textContent || '');
  });
  const paymentSignal = !!document.querySelector(
    'input[autocomplete*="cc-number"],input[name*="number" i][name*="card" i],[aria-label*="pay" i],[class*="shop-pay" i],[class*="paypal" i],[class*="apple-pay" i]'
  );
  return {
    url: location.href,
    add_to_cart_total: atc.length,
    add_to_cart_visible: atc.filter(vis).length,
    has_unselected_variant: hasUnselectedVariant,
    payment_signal: paymentSignal,
  };
})()
"""
