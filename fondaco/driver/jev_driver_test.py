import pytest

from fondaco.driver.jev_driver import JevDriver
from fondaco.driver.base import Settled
from fondaco.driver.nav_guard import NavigationBlockedError
from fondaco.driver.no_pan_guard import PanFieldError


class FakeOps:
    def __init__(self, state=None, settlement=None):
        self._state = state or {}
        self._settlement = settlement or {"placed": False}
        self._url = "https://mock.shop.test/checkout"
        self.calls = []

    def start(self, url): self._url = url; self.calls.append(("start", url))
    def drive(self, goal, stop, allowlist, max_steps): self.calls.append(("drive", goal)); self._url = "https://mock.shop.test/checkout"; return self._url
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


def driver(state=STATE, settlement=None):
    ops = FakeOps(state, settlement)
    d = JevDriver(["mock.shop.test"], ops=ops)
    d.init()
    return d, ops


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
