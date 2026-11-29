import pytest

from fondaco.checkout.contract import ApprovalCard, NeedsApproval, Receipt, ReceiptResult, ExpiredResult, is_terminal, needs_relay
from fondaco.checkout.session import CheckoutSession, SessionExpiredError, SessionRegistry
from fondaco.checkout.settlement import interpret_settlement, is_paid
from fondaco.driver.base import CvvRequired, FraudHold, PlacedUnconfirmed, Settled


class StubDriver:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class MutableClock:
    def __init__(self, t):
        self.t = t

    def now(self):
        return self.t


def receipt(key: str) -> ReceiptResult:
    return ReceiptResult(
        idempotency_key=key,
        receipt=Receipt(merchant_domain="shop.example.com", total=1000, currency="USD", line_items=[], settlement_reference="ref_1"),
    )


# -- CheckoutSession (SC5) ------------------------------------------------

async def test_await_then_resume_runs_continuation():
    session = CheckoutSession(StubDriver(), gen_token=lambda: "tok-1")

    async def cont():
        return receipt("k1")

    token, _ = session.await_approval(60_000, cont)
    assert token == "tok-1"
    assert session.state == "awaiting_approval"
    res = await session.resume()
    assert res.status == "RECEIPT"
    assert session.state == "resumed"


async def test_resume_after_expiry_raises_and_closes():
    clock = MutableClock(1000)
    session = CheckoutSession(StubDriver(), clock=clock)

    async def cont():
        return receipt("k2")

    session.await_approval(5000, cont)
    assert not session.is_expired()
    clock.t = 1000 + 5000
    assert session.is_expired()
    with pytest.raises(SessionExpiredError):
        await session.resume()
    assert session.state == "closed"


def test_registry_resolves_by_token():
    reg = SessionRegistry()
    session = CheckoutSession(StubDriver(), gen_token=lambda: "tok-x")

    async def cont():
        return receipt("k3")

    session.await_approval(60_000, cont)
    reg.register(session)
    assert reg.get("tok-x") is session
    assert reg.get("nope") is None


async def test_cannot_resume_twice():
    session = CheckoutSession(StubDriver())

    async def cont():
        return receipt("k4")

    session.await_approval(60_000, cont)
    await session.resume()
    with pytest.raises(RuntimeError, match="cannot resume"):
        await session.resume()


# -- contract helpers (SC2) ----------------------------------------------

def test_needs_approval_not_retryable_relays():
    r = NeedsApproval(
        idempotency_key="k",
        resume_token="t",
        approval=ApprovalCard(merchant_domain="shop.example.com", total=1000, currency="USD", line_items=[], reason="3ds", expires_at=0),
    )
    assert r.retryable is False
    assert needs_relay(r) is True
    assert is_terminal(r) is False


def test_expired_restarts_and_retryable():
    r = ExpiredResult(idempotency_key="k")
    assert r.next_action == "restart"
    assert r.retryable is True


# -- settlement (SC6) -----------------------------------------------------

def test_only_settled_is_paid():
    assert is_paid(interpret_settlement(Settled(reference="pi_123"))) is True


def test_placed_without_settlement_not_paid():
    o = interpret_settlement(PlacedUnconfirmed())
    assert is_paid(o) is False and o.kind == "unconfirmed"


def test_cvv_and_fraud_non_success():
    assert is_paid(interpret_settlement(CvvRequired())) is False
    assert is_paid(interpret_settlement(FraudHold())) is False
