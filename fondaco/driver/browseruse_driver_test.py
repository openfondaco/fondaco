import pytest

from fondaco.driver.browseruse_driver import BrowserUseDriver
from fondaco.driver.base import Settled
from fondaco.driver.nav_guard import NavigationBlockedError
from fondaco.driver.no_pan_guard import PanFieldError


def make_driver(responses=None):
    responses = responses or {}
    calls = []

    async def runner(task, schema):
        calls.append(task)
        name = schema.__name__
        return responses.get(name, {"current_url": "https://mock.shop.test/checkout"})

    return BrowserUseDriver(["mock.shop.test"], runner=runner), calls


async def test_guards_goto_off_allowlist():
    d, calls = make_driver()
    await d.init()
    with pytest.raises(NavigationBlockedError):
        await d.goto("https://evil.test/")
    assert calls == []  # never reached browser-use


async def test_guards_card_field():
    d, calls = make_driver()
    await d.init()
    with pytest.raises(PanFieldError):
        await d.fill_field(_fd("cardNumber"), "4111111111111111")
    assert calls == []


async def test_observe_products_major_to_minor():
    d, _ = make_driver({"_Products": {"current_url": "x", "products": [{"title": "Blue Widget", "price": 24.99, "currency": "USD", "variant": "Blue", "url": "https://mock.shop.test/p/1"}]}})
    await d.init()
    products = await d.observe_products()
    assert products[0].price == 2499
    assert products[0].ref == "https://mock.shop.test/p/1"


async def test_order_summary_major_to_minor():
    d, _ = make_driver({"_OrderSummary": {"merchant_domain": "mock.shop.test", "currency": "USD", "total": 29.99, "line_items": [{"title": "Blue Widget", "qty": 1, "amount": 24.99}], "current_url": "x"}})
    await d.init()
    s = await d.extract_order_summary()
    assert s.total == 2999 and s.line_items[0].amount == 2499


async def test_shop_pay_is_native_kind():
    d, _ = make_driver({"_PaymentMethods": {"current_url": "x", "methods": [{"kind": "shop-pay", "label": "Shop Pay"}, {"kind": "raw-pan-form", "label": "Card"}]}})
    await d.init()
    methods = await d.list_payment_methods()
    assert [m.kind for m in methods] == ["shop-pay", "raw-pan-form"]


async def test_settlement_settled():
    d, _ = make_driver({"_Settlement": {"settled": True, "reference": "pi_123", "current_url": "x"}})
    await d.init()
    sig = await d.settlement_signal()
    assert isinstance(sig, Settled) and sig.reference == "pi_123"


async def test_current_url_tracks_runner():
    d, _ = make_driver({"_CheckoutState": {"current_url": "https://mock.shop.test/checkout"}})
    await d.init()
    await d.goto_checkout()
    assert d.current_url() == "https://mock.shop.test/checkout"


async def test_goto_checkout_collapses_into_one_cached_read():
    # One combined checkout-page read; the three extractions then hit the cache
    # and do NOT run the agent again (SPE-210).
    state = {
        "current_url": "https://mock.shop.test/checkout",
        "merchant_domain": "mock.shop.test",
        "currency": "USD",
        "total": 29.99,
        "line_items": [{"title": "Blue Widget", "qty": 1, "amount": 24.99}],
        "required_fields": [{"name": "email", "label": "Email", "pref_key": "contact.email", "required": True}],
        "payment_methods": [{"kind": "shop-pay", "label": "Shop Pay"}],
    }
    d, calls = make_driver({"_CheckoutState": state})
    await d.init()
    await d.goto_checkout()
    runs_after_nav = len(calls)

    fields = await d.required_fields()
    methods = await d.list_payment_methods()
    summary = await d.extract_order_summary()

    assert len(calls) == runs_after_nav  # no extra agent runs — all from cache
    assert fields[0].pref_key == "contact.email"
    assert methods[0].kind == "shop-pay"
    assert summary.total == 2999


async def test_fill_fields_single_task_and_guards():
    d, calls = make_driver()
    await d.init()
    await d.fill_fields([(_fd("email"), "ada@example.com"), (_fd("city"), "London")])
    assert len(calls) == 1  # both fills in one agent task

    # a card field is refused before any task runs
    d2, calls2 = make_driver()
    await d2.init()
    with pytest.raises(PanFieldError):
        await d2.fill_fields([(_fd("email"), "x"), (_fd("cardNumber"), "4111")])
    assert calls2 == []


def test_llm_config_from_args_and_env(monkeypatch):
    # explicit args (e.g. route via OpenRouter)
    d = BrowserUseDriver(["x"], model="openai/gpt-4o", base_url="https://openrouter.ai/api/v1", api_key="sk-or-test")
    assert d._model == "openai/gpt-4o"
    assert d._base_url == "https://openrouter.ai/api/v1"
    assert d._api_key == "sk-or-test"

    # env fallback
    monkeypatch.setenv("FONDACO_MODEL", "anthropic/claude-3.5-sonnet")
    monkeypatch.setenv("FONDACO_LLM_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("FONDACO_LLM_API_KEY", "sk-or-env")
    d2 = BrowserUseDriver(["x"])
    assert d2._model == "anthropic/claude-3.5-sonnet"
    assert d2._base_url == "https://openrouter.ai/api/v1"
    assert d2._api_key == "sk-or-env"


def _fd(name):
    from fondaco.driver.base import FieldDescriptor

    return FieldDescriptor(name=name)
