"""The checkout orchestrator — the core mechanic. Runs the documented flow against
a BrowserDriver, so it works identically on the mock merchant (tests) and the
live browser-use driver (the spike). It wires the two policy choke points, the
human handoff, and the settlement rule into the agent-first return contract.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Optional, Union

from ..driver.base import BaseBrowserDriver, PaymentMethod
from ..driver.nav_guard import NavigationBlockedError
from ..driver.no_pan_guard import PanFieldError
from ..policy.evaluate import evaluate_policy
from ..policy.parse import ParsedPolicyDocument
from ..policy.schemas import Merchant, Offer, PurchaseIntent
from ..vault.prefs import resolve_pref
from .contract import (
    ApprovalCard,
    CartUrl,
    CheckoutInput,
    CheckoutResult,
    CheckoutTarget,
    DeniedResult,
    NeedsApproval,
    ProductQuery,
    ProductUrl,
    Receipt,
    ReceiptResult,
    failed,
    manual,
)
from .idempotency import IdempotencyRecord, IdempotencyStore, InMemoryIdempotencyStore
from .session import CheckoutSession, Clock, SessionExpiredError, SessionRegistry, SystemClock
from .settlement import interpret_settlement

DriverFactory = Callable[[list[str], CheckoutTarget], Awaitable[BaseBrowserDriver]]

DEFAULT_APPROVAL_TTL_MS = 15 * 60 * 1000
_NATIVE_KINDS: set[str] = {"saved-card", "apple-pay", "shop-pay", "google-pay", "link", "paypal"}


def allowlist_from_policy(documents: list[ParsedPolicyDocument]) -> list[str]:
    """Derive the nav allowlist from the policy's can-rule merchant_domain globs.
    This ties choke point #1 (nav) to the policy (SC3)."""
    globs: list[str] = []
    seen: set[str] = set()
    for doc in documents:
        for rule in doc.rules:
            if rule.effect != "can" or not rule.where or not rule.where.merchant_domain:
                continue
            for p in rule.where.merchant_domain:
                if p not in seen:
                    seen.add(p)
                    globs.append(p)
    return globs


class CheckoutEngine:
    def __init__(
        self,
        driver_factory: DriverFactory,
        idempotency: Optional[IdempotencyStore] = None,
        registry: Optional[SessionRegistry] = None,
        clock: Optional[Clock] = None,
    ) -> None:
        self._driver_factory = driver_factory
        self._idempotency = idempotency or InMemoryIdempotencyStore()
        self._registry = registry or SessionRegistry()
        self._clock = clock or SystemClock()

    async def checkout(self, input: CheckoutInput) -> CheckoutResult:
        key = input.idempotency_key
        if not key:
            return failed("", "idempotency_key is required", retryable=False)

        existing = self._idempotency.get(key)
        if existing:  # never drive twice
            return existing.result

        allowlist = allowlist_from_policy(input.constraints.policy)
        driver = await self._driver_factory(allowlist, input.target)
        session = CheckoutSession(driver, clock=self._clock)
        session.idempotency_key = key

        try:
            result = await self._drive(driver, session, input, key)
        except Exception as e:  # noqa: BLE001
            result = self._map_error(e, key)

        self._idempotency.set(key, IdempotencyRecord(result=result, session_id=session.id))
        if result.status == "NEEDS_APPROVAL":
            self._registry.register(session)  # keep browser alive for resume
        else:
            await session.close()
        return result

    async def resume_after_approval(self, resume_token: str) -> CheckoutResult:
        session = self._registry.get(resume_token)
        if session is None:
            return failed("", "unknown or already-consumed resume token", retryable=False)
        self._registry.delete(resume_token)  # single-use
        key = session.idempotency_key or ""

        try:
            result = await session.resume()
        except SessionExpiredError:
            from .contract import ExpiredResult

            result = ExpiredResult(idempotency_key=key)
        except Exception as e:  # noqa: BLE001
            result = self._map_error(e, key)
        await session.close()
        self._idempotency.set(key, IdempotencyRecord(result=result))
        return result

    # -- the flow -----------------------------------------------------------

    async def _drive(self, driver: BaseBrowserDriver, session: CheckoutSession, input: CheckoutInput, key: str) -> CheckoutResult:
        target = input.target
        constraints = input.constraints

        # Step 1: open.
        await driver.goto(_start_url(target))

        # Step 2: search + pick the right result.
        if isinstance(target, ProductQuery):
            await driver.search(target.query)
            candidates = await driver.observe_products()
            matches = [
                c
                for c in candidates
                if target.query.lower() in c.title.lower()
                and (target.expected_price is None or c.price == target.expected_price)
                and (target.expected_variant is None or c.variant == target.expected_variant)
            ]
            if not matches:
                return failed(key, "no product matched the query", retryable=False)
            if len(matches) > 1:
                detail = "; ".join(f"{m.title} ({m.variant or '-'}, {m.price})" for m in matches)
                return manual(key, "ambiguous_product", f'{len(matches)} products matched "{target.query}": {detail}')
            await driver.add_to_cart(matches[0].ref)
        else:
            candidates = await driver.observe_products()
            if candidates:
                await driver.add_to_cart(candidates[0].ref)

        # Step 3: go to checkout.
        await driver.goto_checkout()

        # Step 4: fill forms from vault prefs — never invent data. Resolve ALL
        # required fields first (pausing on any missing pref), then fill them in
        # one batched driver call (SPE-210); the no-PAN guard still fires per field.
        pairs: list[tuple] = []
        for fld in await driver.required_fields():
            if not fld.required:
                continue
            if not fld.pref_key:
                return manual(key, "missing_field", f"required field '{fld.name}' has no vault pref mapping")
            value = resolve_pref(constraints.prefs, fld.pref_key)
            if not value:
                return manual(key, "missing_field", f"no vault pref for required field '{fld.name}' ({fld.pref_key})")
            pairs.append((fld, value))
        if pairs:
            await driver.fill_fields(pairs)

        # SPE-223: advance to the payment step so the gate sees the FINAL total
        # (shipping + tax), unless the caller opted to gate on the current total.
        if constraints.gate_on_final_total:
            await driver.advance_to_final_total()

        # Step 5: read the total and gate FIRST. If we never reached a real
        # checkout the total is 0 — report that rather than misdiagnosing the
        # payment stack (SPE-229: payment detection on a stalled product page
        # otherwise returns a misleading "unsupported_stack"). This also keeps the
        # amount gate strictly ahead of any payment action.
        summary = await driver.extract_order_summary()
        # SPE-221: never gate on an unverified amount. If the total couldn't be
        # read, pause to the human rather than guess at the spend limit.
        if summary.total <= 0:
            return manual(key, "total_unreadable", "could not read the order total reliably (checkout may not have been reached); a human must verify before payment")

        # Step 6: select payment — prefer the profile's card, then any native;
        # NEVER a raw-PAN form.
        methods = await driver.list_payment_methods()
        native = _select_payment(methods, constraints.prefs.card)
        if native is None:
            only_raw = any(m.kind == "raw-pan-form" for m in methods)
            return manual(
                key,
                "unsupported_stack",
                "merchant offers only a raw card-number form; no-PAN invariant cannot type it"
                if only_raw
                else "no native saved-card / Apple Pay / Link payment method found",
            )
        await driver.select_payment_method(native.ref)
        offer_id = target.query if isinstance(target, ProductQuery) else summary.merchant_domain
        intent = PurchaseIntent(
            merchant=Merchant(domain=summary.merchant_domain),
            offer=Offer(id=offer_id, title=summary.line_items[0].title if summary.line_items else "order", categories=[]),
            amount=summary.total,
            currency=summary.currency,
        )

        # Step 7: pre-payment gate.
        decision = await evaluate_policy(constraints.policy, intent, vault=constraints.spend_context)
        if decision.status == "denied":
            return DeniedResult(idempotency_key=key, reason=decision.reason)

        # Human authenticates every payment: always pause here (invariant).
        reason = "policy_approval_required" if decision.status == "approval_required" else "payment_authentication"
        ttl = constraints.approval_ttl_ms or DEFAULT_APPROVAL_TTL_MS

        async def continuation() -> CheckoutResult:
            return await self._settle(driver, key, summary)

        resume_token, expires_at = session.await_approval(ttl, continuation)
        approval = ApprovalCard(
            merchant_domain=summary.merchant_domain,
            total=summary.total,
            currency=summary.currency,
            line_items=summary.line_items,
            reason=reason,
            expires_at=expires_at,
        )
        return NeedsApproval(idempotency_key=key, resume_token=resume_token, approval=approval)

    # Step 8: resume -> submit -> confirm settlement.
    async def _settle(self, driver: BaseBrowserDriver, key: str, summary) -> CheckoutResult:
        await driver.submit_payment()
        outcome = interpret_settlement(await driver.settlement_signal())
        if outcome.kind == "settled":
            return ReceiptResult(
                idempotency_key=key,
                receipt=Receipt(
                    merchant_domain=summary.merchant_domain,
                    total=summary.total,
                    currency=summary.currency,
                    line_items=summary.line_items,
                    settlement_reference=outcome.reference,
                ),
            )
        if outcome.kind == "cvv_required":
            return manual(key, "cvv_required", "merchant re-prompted for CVV; cannot proceed without typing card data")
        if outcome.kind == "challenge":
            return manual(key, f"challenge_{outcome.challenge}", "a browser challenge appeared after submit; human must complete it")
        if outcome.kind == "unconfirmed":
            return failed(key, outcome.reason, retryable=True)
        if outcome.kind == "fraud_hold":
            return failed(key, "payment held / reversed by the PSP fraud check; not settled", retryable=False)
        return failed(key, outcome.reason, retryable=False)

    def _map_error(self, err: Exception, key: str) -> CheckoutResult:
        if isinstance(err, NavigationBlockedError):
            return DeniedResult(idempotency_key=key, reason=str(err))
        if isinstance(err, PanFieldError):
            return manual(key, "pan_field_blocked", str(err))
        return failed(key, str(err), retryable=False)


def _select_payment(methods: list[PaymentMethod], card_ref) -> Optional[PaymentMethod]:
    """Prefer the native saved-card matching the profile's card (by last4, then
    brand); else the first native method; else None (SPE-226)."""
    natives = [m for m in methods if m.kind in _NATIVE_KINDS]
    if not natives:
        return None
    if card_ref is not None:
        last4 = getattr(card_ref, "last4", "") or ""
        brand = (getattr(card_ref, "brand", "") or "").lower()
        if last4:
            for m in natives:
                if m.kind == "saved-card" and last4 in m.label:
                    return m
        if brand:
            for m in natives:
                if m.kind == "saved-card" and brand in m.label.lower():
                    return m
    return natives[0]


def _start_url(target: CheckoutTarget) -> str:
    if isinstance(target, ProductQuery):
        return target.start_url
    if isinstance(target, (ProductUrl, CartUrl)):
        return target.url
    raise ValueError("unknown target")
