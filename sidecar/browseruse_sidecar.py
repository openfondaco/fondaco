#!/usr/bin/env python3
"""
Fondaco browser-use sidecar.

A long-running process that speaks line-delimited JSON-RPC over stdin/stdout and
drives a real browser via browser-use (jev). It is the Python half of Fondaco's
pluggable `browseruse` engine; the TypeScript half (BrowserUseDriver) spawns this
and calls it. browser-use was chosen for this engine because its full-DOM /
injected-JS element detection drives portal/drawer SPAs that the accessibility-
snapshot engine (Stagehand) could not reach (SPE-198 finding).

Safety note: the no-PAN and nav-allowlist guards live in the TypeScript driver,
which runs BEFORE any goto/fill_field RPC reaches here. browser-use's own
allowed_domains is also set, as defence in depth. This process never decides
policy; it only executes already-guarded actions.

Protocol (one JSON object per line):
  request : {"id": <int>, "method": <str>, "params": {...}}
  response: {"id": <int>, "result": {...}}  |  {"id": <int>, "error": <str>}

Methods: start, goto, act, observe_products, order_summary, required_fields,
         fill_field, payment_methods, settlement, close
"""
import asyncio
import json
import sys
from typing import Any

from pydantic import BaseModel

from browser_use import Agent, Browser
from browser_use.llm import ChatOpenAI


# ---- structured output models (one per extraction) ----------------------

class Ack(BaseModel):
    current_url: str = ""
    note: str = ""


class Product(BaseModel):
    title: str = ""
    price: float = 0           # minor units if the page shows them; else major
    currency: str = "USD"
    variant: str = ""
    url: str = ""


class Products(BaseModel):
    products: list[Product] = []
    current_url: str = ""


class LineItem(BaseModel):
    title: str = ""
    qty: int = 1
    amount: float = 0


class OrderSummary(BaseModel):
    merchant_domain: str = ""
    currency: str = "USD"
    total: float = 0
    line_items: list[LineItem] = []
    current_url: str = ""


class Field(BaseModel):
    name: str = ""
    label: str = ""
    pref_key: str = ""
    required: bool = True


class RequiredFields(BaseModel):
    fields: list[Field] = []
    current_url: str = ""


class PayMethod(BaseModel):
    kind: str = "other"        # apple-pay | shop-pay | google-pay | paypal | link | saved-card | raw-pan-form | other
    label: str = ""


class PaymentMethods(BaseModel):
    methods: list[PayMethod] = []
    current_url: str = ""


class Settlement(BaseModel):
    placed: bool = False
    settled: bool = False
    reference: str = ""
    cvv_prompt: bool = False
    declined: bool = False
    challenge: str = "none"    # 3ds | captcha | login | none
    current_url: str = ""


# ---- the sidecar --------------------------------------------------------

class Sidecar:
    def __init__(self) -> None:
        self.browser: Browser | None = None
        self.model = "gpt-5.4"

    async def start(self, params: dict[str, Any]) -> dict[str, Any]:
        self.model = params.get("model") or self.model
        # Fondaco policy globs use "**." for multi-level subdomains; browser-use's
        # allowed_domains uses "*." (which already spans multi-level). Translate so
        # the SAME allowlist enforces choke point #1 here too (defence in depth).
        allowlist = [d.replace("**.", "*.") for d in (params.get("allowlist") or [])]
        self.browser = Browser(
            "chromium",
            headless=bool(params.get("headless", False)),
            allowed_domains=allowlist or None,
            keep_alive=True,
        )
        await self.browser.start()
        return {"ok": True}

    def _llm(self) -> ChatOpenAI:
        return ChatOpenAI(model=self.model)

    async def _run(self, task: str, schema: type[BaseModel]) -> dict[str, Any]:
        if self.browser is None:
            raise RuntimeError("sidecar not started")
        agent = Agent(task=task, llm=self._llm(), browser=self.browser, output_model_schema=schema)
        history = await agent.run(max_steps=int_env("FONDACO_MAX_STEPS", 20))
        out = history.structured_output
        if out is not None:
            return out.model_dump()
        # Fall back to the raw final text if structured parsing failed.
        return {"current_url": "", "note": history.final_result() or ""}

    # -- RPC methods --

    async def goto(self, p: dict[str, Any]) -> dict[str, Any]:
        url = p["url"]
        return await self._run(
            f"Navigate directly to {url}. If a cookie or region popup appears, dismiss it. "
            f"Then report the final URL in current_url.",
            Ack,
        )

    async def act(self, p: dict[str, Any]) -> dict[str, Any]:
        return await self._run(p["task"] + " Report the final URL in current_url.", Ack)

    async def observe_products(self, _p: dict[str, Any]) -> dict[str, Any]:
        return await self._run(
            "List the product results currently visible: title, price (number), currency (ISO 4217), "
            "variant, and product url. Populate current_url.",
            Products,
        )

    async def order_summary(self, _p: dict[str, Any]) -> dict[str, Any]:
        return await self._run(
            "Read the order/cart summary on the current page: merchant_domain, currency (ISO 4217), "
            "total (grand total), and line_items (title, qty, amount). Populate current_url. Do not pay.",
            OrderSummary,
        )

    async def required_fields(self, _p: dict[str, Any]) -> dict[str, Any]:
        return await self._run(
            "List the required shipping/contact input fields on this checkout form as fields[], each with "
            "name, label, and a pref_key chosen from: shipping.name, shipping.line1, shipping.line2, "
            "shipping.city, shipping.state, shipping.postal_code, shipping.country, contact.email, "
            "contact.phone. Populate current_url. Do not fill anything.",
            RequiredFields,
        )

    async def fill_field(self, p: dict[str, Any]) -> dict[str, Any]:
        # Already guarded in TS: this is never a card/CVV field.
        return await self._run(
            f'Fill the "{p.get("label") or p.get("name")}" field with "{p["value"]}". '
            f"Do not submit. Populate current_url.",
            Ack,
        )

    async def payment_methods(self, _p: dict[str, Any]) -> dict[str, Any]:
        return await self._run(
            "List the available payment methods/buttons on this page as methods[], each with kind "
            "(one of apple-pay, shop-pay, google-pay, paypal, link, saved-card, raw-pan-form, other) and a "
            "label. Populate current_url. Do not select or submit anything.",
            PaymentMethods,
        )

    async def settlement(self, _p: dict[str, Any]) -> dict[str, Any]:
        return await self._run(
            "Inspect the current page for an order confirmation/settlement: placed (bool), settled (bool), "
            "reference, cvv_prompt (bool), declined (bool), challenge (3ds|captcha|login|none). "
            "Populate current_url. Do not take any action.",
            Settlement,
        )

    async def close(self, _p: dict[str, Any]) -> dict[str, Any]:
        if self.browser is not None:
            await self.browser.kill()
            self.browser = None
        return {"ok": True}


def int_env(name: str, default: int) -> int:
    import os

    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


async def main() -> None:
    sidecar = Sidecar()
    loop = asyncio.get_event_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)

    def send(obj: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()

    while True:
        line = await reader.readline()
        if not line:
            break
        try:
            req = json.loads(line.decode("utf-8"))
        except json.JSONDecodeError:
            continue
        rid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        handler = getattr(sidecar, method, None)
        if handler is None:
            send({"id": rid, "error": f"unknown method: {method}"})
            continue
        try:
            result = await handler(params)
            send({"id": rid, "result": result})
        except Exception as e:  # noqa: BLE001
            send({"id": rid, "error": f"{type(e).__name__}: {e}"})
        if method == "close":
            break


if __name__ == "__main__":
    asyncio.run(main())
