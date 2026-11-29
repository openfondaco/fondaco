"""The LIVE driver — browser-use (jev), IN-PROCESS. This is the payoff of the
Python-native migration: no sidecar, no JSON-RPC. The checkout orchestrator calls
these methods directly and browser-use runs in the same event loop.

It subclasses BaseBrowserDriver, so the nav-allowlist and no-PAN guards are
enforced before any action; browser-use's own allowed_domains is set from the
policy allowlist as defence in depth. browser-use was chosen because its full-DOM
/ injected-JS detection drives portal/drawer SPAs and reaches first-party hosted
checkout past third-party wallet redirects (SPE-198 finding).

Collapsing the per-method agent runs into one navigation task is SPE-210.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Optional

from pydantic import BaseModel

from .base import (
    BaseBrowserDriver,
    Challenge,
    CvvRequired,
    Failed,
    FieldDescriptor,
    OrderLineItem,
    OrderSummary,
    PaymentMethod,
    PaymentMethodKind,
    PlacedUnconfirmed,
    ProductCandidate,
    Settled,
    SettlementSignal,
)

# Structured-output models for extractions (major units as displayed).


class _Ack(BaseModel):
    current_url: str = ""
    note: str = ""


class _Product(BaseModel):
    title: str = ""
    price: float = 0
    currency: str = "USD"
    variant: str = ""
    url: str = ""


class _Products(BaseModel):
    products: list[_Product] = []
    current_url: str = ""


class _LineItem(BaseModel):
    title: str = ""
    qty: int = 1
    amount: float = 0


class _OrderSummary(BaseModel):
    merchant_domain: str = ""
    currency: str = "USD"
    total: float = 0
    line_items: list[_LineItem] = []
    current_url: str = ""


class _Field(BaseModel):
    name: str = ""
    label: str = ""
    pref_key: str = ""
    required: bool = True


class _RequiredFields(BaseModel):
    fields: list[_Field] = []
    current_url: str = ""


class _PayMethod(BaseModel):
    kind: str = "other"
    label: str = ""


class _PaymentMethods(BaseModel):
    methods: list[_PayMethod] = []
    current_url: str = ""


class _Settlement(BaseModel):
    placed: bool = False
    settled: bool = False
    reference: str = ""
    cvv_prompt: bool = False
    declined: bool = False
    challenge: str = "none"
    current_url: str = ""


class _CheckoutState(BaseModel):
    """One combined read taken once the checkout page is reached (SPE-210): the
    order summary + required fields + payment methods in a single agent task,
    instead of three separate extractions."""

    current_url: str = ""
    merchant_domain: str = ""
    currency: str = "USD"
    total: float = 0
    line_items: list[_LineItem] = []
    required_fields: list[_Field] = []
    payment_methods: list[_PayMethod] = []


Runner = Callable[[str, type], Awaitable[dict]]

_KINDS: dict[str, PaymentMethodKind] = {
    "apple-pay": "apple-pay",
    "shop-pay": "shop-pay",
    "google-pay": "google-pay",
    "paypal": "paypal",
    "link": "link",
    "saved-card": "saved-card",
    "raw-pan-form": "raw-pan-form",
    "other": "other",
}


class BrowserUseDriver(BaseBrowserDriver):
    def __init__(
        self,
        allowlist: list[str],
        *,
        headless: bool = False,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        user_data_dir: Optional[str] = None,
        max_steps: int = 20,
        runner: Optional[Runner] = None,
    ) -> None:
        super().__init__(allowlist)
        import os

        self._headless = headless
        # One LLM powers the engine (act/observe/extract). Route it anywhere that
        # speaks the OpenAI API — OpenAI directly, or an aggregator like OpenRouter
        # (set FONDACO_LLM_BASE_URL=https://openrouter.ai/api/v1 + FONDACO_LLM_API_KEY
        # + FONDACO_MODEL=openai/gpt-4o). Fondaco's core needs no model.
        self._model = model or os.environ.get("FONDACO_MODEL") or "gpt-5.4"
        self._base_url = base_url or os.environ.get("FONDACO_LLM_BASE_URL")
        self._api_key = api_key or os.environ.get("FONDACO_LLM_API_KEY")
        self._user_data_dir = user_data_dir
        self._max_steps = max_steps
        self._runner = runner  # test seam: bypass browser-use
        self._browser = None
        self._pending_ref: Optional[str] = None
        self._state: Optional[dict] = None  # cached combined checkout-page read (SPE-210)

    async def init(self) -> None:
        if self._runner is not None:
            return
        from browser_use import Browser  # lazy: optional dependency

        # Fondaco globs use "**."; browser-use allowed_domains uses "*." (multi-level).
        allowed = [d.replace("**.", "*.") for d in self.allowlist] or None
        self._browser = Browser("chromium", headless=self._headless, allowed_domains=allowed, keep_alive=True)
        await self._browser.start()

    async def _run(self, task: str, schema: type) -> dict:
        if self._runner is not None:
            data = await self._runner(task, schema)
        else:
            from browser_use import Agent
            from browser_use.llm import ChatOpenAI

            llm_kwargs = {"model": self._model}
            if self._base_url:
                llm_kwargs["base_url"] = self._base_url
            if self._api_key:
                llm_kwargs["api_key"] = self._api_key
            agent = Agent(task=task, llm=ChatOpenAI(**llm_kwargs), browser=self._browser, output_model_schema=schema)
            history = await agent.run(max_steps=self._max_steps)
            out = history.structured_output
            data = out.model_dump() if out is not None else {"current_url": "", "note": history.final_result() or ""}
        u = data.get("current_url")
        if isinstance(u, str) and u:
            self._url = u
        return data

    async def _do_goto(self, url: str) -> None:
        await self._run(f"Navigate directly to {url}. Dismiss any cookie/region popup. Report the final URL in current_url.", _Ack)

    async def _do_fill_field(self, field_desc: FieldDescriptor, value: str) -> None:
        # Already guarded in base: never a card/CVV field.
        await self._run(f'Fill the "{field_desc.label or field_desc.name}" field with "{value}". Do not submit. Report current_url.', _Ack)

    async def search(self, query: str) -> None:
        await self._run(f'Search the site for "{query}" and open the results. Report current_url.', _Ack)

    async def observe_products(self) -> list[ProductCandidate]:
        data = await self._run(
            "List the product results visible: title, price (number), currency (ISO 4217), variant, url. Populate current_url.",
            _Products,
        )
        out = []
        for i, p in enumerate(data.get("products", [])):
            out.append(
                ProductCandidate(
                    ref=_s(p.get("url")) or f"result-{i}",
                    title=_s(p.get("title")),
                    price=_minor(p.get("price")),
                    currency=_s(p.get("currency")) or "USD",
                    variant=_s(p.get("variant")) or None,
                    url=_s(p.get("url")) or None,
                )
            )
        return out

    async def add_to_cart(self, ref: str) -> None:
        # No agent run here — the single goto_checkout task does the adding +
        # navigation + extraction in one pass (SPE-210). Just record the target.
        self._pending_ref = ref

    async def goto_checkout(self) -> None:
        # THE collapsed task: add to cart, reach the merchant's first-party
        # checkout, and read the order summary + required fields + payment methods
        # all at once. One agent run replaces add_to_cart + goto_checkout +
        # required_fields + list_payment_methods + extract_order_summary.
        data = await self._run(
            "Add the current product to the cart/bag (pick an available size/variant if required). Then open the "
            "cart and proceed to the merchant's OWN checkout page. If the checkout button redirects to a third-party "
            "wallet domain (e.g. shop.app), do NOT follow it — instead navigate to the merchant's first-party hosted "
            "checkout (e.g. its checkout URL with skip_shop_pay=true). Once on the checkout page, WITHOUT entering any "
            "data or paying, read and return: merchant_domain, currency (ISO 4217), total (grand total), line_items "
            "(title, qty, amount), required_fields (name, label, and a pref_key from shipping.name, shipping.line1, "
            "shipping.line2, shipping.city, shipping.state, shipping.postal_code, shipping.country, contact.email, "
            "contact.phone), and payment_methods (kind in apple-pay/shop-pay/google-pay/paypal/link/saved-card/"
            "raw-pan-form/other, and label). Populate current_url.",
            _CheckoutState,
        )
        self._state = data

    async def required_fields(self) -> list[FieldDescriptor]:
        data = self._state if self._state is not None else await self._run(
            "List the required shipping/contact input fields as fields[], each with name, label, and a pref_key from: "
            "shipping.name, shipping.line1, shipping.line2, shipping.city, shipping.state, shipping.postal_code, "
            "shipping.country, contact.email, contact.phone. Populate current_url. Do not fill anything.",
            _RequiredFields,
        )
        fields = data.get("required_fields", data.get("fields", []))
        return [
            FieldDescriptor(name=_s(f.get("name")) or _s(f.get("label")), label=_s(f.get("label")) or None, required=f.get("required", True), pref_key=_s(f.get("pref_key")) or None)
            for f in fields
        ]

    async def fill_fields(self, pairs: list[tuple[FieldDescriptor, str]]) -> None:
        # Batch all fills into one agent task (SPE-210). Guard every field first —
        # a card/CVV field raises before anything is typed.
        for field_desc, _ in pairs:
            self._guard_field(field_desc)
        listing = "; ".join(f'"{f.label or f.name}" = "{v}"' for f, v in pairs)
        await self._run(f"On the checkout form, fill these fields exactly: {listing}. Do not submit or pay. Report current_url.", _Ack)

    async def list_payment_methods(self) -> list[PaymentMethod]:
        data = self._state if self._state is not None else await self._run(
            "List the payment methods/buttons as methods[], each with kind (apple-pay, shop-pay, google-pay, paypal, "
            "link, saved-card, raw-pan-form, other) and a label. Populate current_url. Do not select anything.",
            _PaymentMethods,
        )
        methods = data.get("payment_methods", data.get("methods", []))
        return [PaymentMethod(ref=_s(m.get("label")) or f"pm-{i}", kind=_KINDS.get(_s(m.get("kind")), "other"), label=_s(m.get("label")) or _s(m.get("kind"))) for i, m in enumerate(methods)]

    async def select_payment_method(self, ref: str) -> None:
        await self._run(f"Select the payment method: {ref}. Do not submit or pay. Report current_url.", _Ack)

    async def extract_order_summary(self) -> OrderSummary:
        data = self._state if self._state is not None else await self._run(
            "Read the order/cart summary: merchant_domain, currency (ISO 4217), total (grand total), line_items "
            "(title, qty, amount). Populate current_url. Do not pay.",
            _OrderSummary,
        )
        return OrderSummary(
            # Authoritative: the REAL host the browser is on is the safety signal
            # (model-asserted domain is advisory).
            merchant_domain=_host(self.current_url()),
            currency=_s(data.get("currency")) or "USD",
            total=_minor(data.get("total")),
            line_items=[OrderLineItem(title=_s(li.get("title")), qty=int(li.get("qty") or 1), amount=_minor(li.get("amount"))) for li in data.get("line_items", [])],
        )

    async def submit_payment(self) -> None:
        await self._run("Place the order / confirm payment using the selected native payment method. Report current_url.", _Ack)

    async def settlement_signal(self) -> SettlementSignal:
        d = await self._run(
            "Inspect the page for an order confirmation/settlement: placed, settled, reference, cvv_prompt, declined, "
            "challenge (3ds|captcha|login|none). Populate current_url. Do not act.",
            _Settlement,
        )
        if d.get("cvv_prompt"):
            return CvvRequired()
        if d.get("challenge") and d["challenge"] != "none":
            return Challenge(kind=d["challenge"])
        if d.get("declined"):
            return Failed(reason="payment declined on page")
        if d.get("settled") and d.get("reference"):
            return Settled(reference=_s(d["reference"]))
        if d.get("placed"):
            return PlacedUnconfirmed()
        return Failed(reason="no order confirmation detected")

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.kill()
            self._browser = None


def _s(v) -> str:
    return v if isinstance(v, str) else (str(v) if isinstance(v, (int, float)) else "")


def _minor(v) -> int:
    try:
        return round(float(v) * 100)
    except (TypeError, ValueError):
        return 0


def _host(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return urlsplit(url if url.startswith("http") else f"https://{url}").hostname or url
    except ValueError:
        return url
