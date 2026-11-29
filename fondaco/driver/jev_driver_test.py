import pytest

from fondaco.driver.jev_driver import JevDriver
from fondaco.driver.base import Settled
from fondaco.driver.nav_guard import NavigationBlockedError
from fondaco.driver.no_pan_guard import PanFieldError


class FakeOps:
    def __init__(self, state=None, settlement=None, total=None, drive_url="https://mock.shop.test/checkout", pm=None):
        self._state = state or {}
        self._settlement = settlement or {"placed": False}
        self._total = total  # None => read_total fails, driver falls back to LLM total
        self._drive_url = drive_url
        self._pm = pm if pm is not None else []  # DOM payment methods ([] => fall back to LLM)
        self._url = "https://mock.shop.test/checkout"
        self.calls = []

    def start(self, url): self._url = url; self.calls.append(("start", url))
    def drive(self, goal, stop, allowlist, max_steps, must_reach=False): self.calls.append(("drive", goal)); self._url = self._drive_url; return self._drive_url
    def read_total(self): self.calls.append(("read_total",)); return self._total
    def read_total_llm(self): self.calls.append(("read_total_llm",)); return self._state.get("total")
    def advance_total(self, allowlist): self.calls.append(("advance_total",))
    def read_payment_methods(self): self.calls.append(("read_payment_methods",)); return self._pm
    def extract(self): self.calls.append(("extract",)); return self._state
    def fill(self, label, value): self.calls.append(("fill", label, value))
    def act_goal(self, goal, allowlist): self.calls.append(("act_goal", goal))
    def settlement(self): return self._settlement
    def current_url(self): return self._url
    def close(self): self.calls.append(("close",))


STATE = {
    "merchant_domain": "mock.shop.test", "currency": "USD", "total": 29.99,
    "line_items": [{"title": "Blue Widget", "qty": 1, "amount": 24.99}],
    "required_fields": [{"name": "email", "label": "Email", "pref_key": "contact.email"}],
    "payment_methods": [{"kind": "shop-pay", "label": "Shop Pay"}, {"kind": "raw-pan-form", "label": "Card"}],
}


def driver(state=STATE, settlement=None, total=None, pm=None):
    ops = FakeOps(state, settlement, total, pm=pm)
    d = JevDriver(["mock.shop.test"], ops=ops)
    d.init()
    return d, ops


async def test_payment_methods_dom_first():
    # DOM detection (frame-aware) is preferred over the LLM read.
    d, _ = driver(pm=[{"kind": "shop-pay", "label": "Shop Pay"}, {"kind": "paypal", "label": "PayPal"}])
    methods = await d.list_payment_methods()
    assert [m.kind for m in methods] == ["shop-pay", "paypal"]


async def test_payment_methods_fall_back_to_llm_when_dom_empty():
    d, _ = driver(pm=[])  # DOM finds nothing -> cached LLM state (shop-pay, raw-pan-form)
    await d.goto_checkout()
    methods = await d.list_payment_methods()
    assert methods[0].kind == "shop-pay"


async def test_guard_goto_off_allowlist():
    d, ops = driver()
    with pytest.raises(NavigationBlockedError):
        await d.goto("https://evil.test/")
    assert not any(c[0] == "start" for c in ops.calls)


async def test_guard_card_field_in_fill_fields():
    from fondaco.driver.base import FieldDescriptor
    d, ops = driver()
    with pytest.raises(PanFieldError):
        await d.fill_fields([(FieldDescriptor(name="email"), "a@b.com"), (FieldDescriptor(name="cardNumber"), "4111")])
    assert not any(c[0] == "fill" for c in ops.calls)  # nothing typed


async def test_goto_checkout_caches_state():
    d, ops = driver()
    await d.goto_checkout()
    fields = await d.required_fields()
    methods = await d.list_payment_methods()
    summary = await d.extract_order_summary()
    assert sum(1 for c in ops.calls if c[0] == "extract") == 1  # one combined read, cached
    assert fields[0].pref_key == "contact.email"
    assert methods[0].kind == "shop-pay"
    assert summary.total == 2999 and summary.line_items[0].amount == 2499


async def test_fill_fields_batches_guarded():
    from fondaco.driver.base import FieldDescriptor
    d, ops = driver()
    await d.fill_fields([(FieldDescriptor(name="email", label="Email"), "a@b.com"), (FieldDescriptor(name="city", label="City"), "London")])
    assert [c for c in ops.calls if c[0] == "fill"] == [("fill", "Email", "a@b.com"), ("fill", "City", "London")]


async def test_settlement_mapping():
    d, _ = driver(settlement={"settled": True, "reference": "pi_1"})
    sig = await d.settlement_signal()
    assert isinstance(sig, Settled) and sig.reference == "pi_1"


def _state(total):
    return {**STATE, "total": total}


async def test_dom_and_llm_agree_uses_total():
    d, _ = driver(state=_state(17.42), total={"amount": "$17.42", "currency": "$", "label": "Total $17.42"})
    await d.goto_checkout()
    s = await d.extract_order_summary()
    assert s.total == 1742 and s.currency == "USD"


async def test_dom_and_llm_disagree_pauses():
    # Independent reads disagree -> total 0 -> orchestrator NEEDS_MANUAL (never gate on a guess).
    d, _ = driver(state=_state(99.99), total={"amount": "$17.42", "label": "Total $17.42"})
    await d.goto_checkout()
    s = await d.extract_order_summary()
    assert s.total == 0


async def test_llm_only_when_dom_fails():
    d, _ = driver(state=_state(29.99), total=None)  # DOM read returns nothing
    await d.goto_checkout()
    s = await d.extract_order_summary()
    assert s.total == 2999


async def test_not_reaching_checkout_yields_zero_total():
    # Drive stalled on the product page -> never gate on a wrong-page amount.
    ops = FakeOps(STATE, total={"amount": "$10.00"}, drive_url="https://www.shop.test/products/x")
    d = JevDriver(["**.shop.test", "shop.test"], ops=ops)
    d.init()
    await d.goto_checkout()
    s = await d.extract_order_summary()
    assert s.total == 0  # -> orchestrator returns NEEDS_MANUAL(total_unreadable)
