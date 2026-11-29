"""The LIVE fast engine — jev-ultrafast (TypeSafe), in-process. Screenshot-free,
indexed-action; drives real retail SPAs to first-party checkout in seconds (SPE-216).

Two generic fixes make jev reliable on re-rendering/overlay-heavy SPAs:
  1. click-through: before a click, set pointer-events:none on whatever covers the
     target's centre until elementFromPoint resolves to it (defeats jev's
     "covered" StalePage — e.g. decorative button-overlay spans).
  2. settle: a short pause after each click so SPA drawers/animations render
     before the next model.choose.

It subclasses BaseBrowserDriver, so the nav-allowlist + no-PAN guards are enforced
in Python before any action; the choose-loop also re-checks the allowlist each step
(choke point #1 for in-loop navigations). jev needs a running Chrome over CDP
(BU_CDP_URL) + TYPESAFE_API_KEY + a text model (TEXT_MODEL_*). Never imported by the
core/tests, which run with zero install.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from typing import Optional, Protocol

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
from .nav_guard import assert_navigation_allowed

# SPE-228: generic add-to-cart click for when the button is hidden from jev's
# visible action space. Finds a button by text, scrolls it into view, clicks it.
# Never touches a card field (no-PAN intact).
_ADD_TO_CART_JS = r"""
(() => {
  const els = [...document.querySelectorAll('button,[role=button],input[type=submit],a')];
  const b = els.find(e => /add to (cart|bag|basket)|add to tote/i.test((e.textContent || e.value || e.getAttribute('aria-label') || '')));
  if (!b) return false;
  try { b.scrollIntoView({ block: 'center' }); } catch (e) {}
  try { b.click(); } catch (e) { return false; }
  return true;
})()
"""

_KINDS: dict[str, PaymentMethodKind] = {
    "apple-pay": "apple-pay", "shop-pay": "shop-pay", "google-pay": "google-pay",
    "paypal": "paypal", "link": "link", "saved-card": "saved-card",
    "raw-pan-form": "raw-pan-form", "other": "other",
}

_EXTRACT_PROMPT = (
    "From this checkout page text, return STRICT JSON with keys: merchant_domain (string), currency (ISO 4217), "
    "total (grand total as a decimal in MAJOR currency units, e.g. 17.42 for $17.42 — never in cents), "
    "line_items (array of {title, qty, amount in major units}), required_fields (array of {name, label, "
    "pref_key} where pref_key is one of shipping.name/shipping.line1/shipping.line2/shipping.city/shipping.state/"
    "shipping.postal_code/shipping.country/contact.email/contact.phone), payment_methods (array of {kind in "
    "apple-pay/shop-pay/google-pay/paypal/link/saved-card/raw-pan-form/other, label}). Only the JSON object."
)


class JevOps(Protocol):
    """Low-level jev mechanics, injectable so JevDriver is unit-testable without jev."""
    def start(self, url: str) -> None: ...
    def drive(self, goal: str, stop_substrings: list[str], allowlist: list[str], max_steps: int, must_reach: bool = False) -> str: ...
    def read_total(self) -> Optional[dict]: ...      # deterministic DOM total, fresh (SPE-221/223)
    def read_total_llm(self) -> Optional[float]: ...  # fresh LLM total (major units) — cross-check
    def advance_total(self, allowlist: list[str]) -> None: ...  # drive to payment step for the final total (SPE-223)
    def read_payment_methods(self) -> list[dict]: ...  # DOM/actions-based payment detection (SPE-224)
    def extract(self) -> dict: ...
    def fill(self, label: str, value: str) -> None: ...
    def act_goal(self, goal: str, allowlist: list[str]) -> None: ...
    def settlement(self) -> dict: ...
    def current_url(self) -> str: ...
    def close(self) -> None: ...


class JevDriver(BaseBrowserDriver):
    def __init__(self, allowlist: list[str], *, ops: Optional[JevOps] = None, cdp_url: str = "http://localhost:9222", model: Optional[str] = None, max_steps: int = 14, flow_cache: bool = True, flows_dir: Optional[str] = None) -> None:
        super().__init__(allowlist)
        self._ops = ops
        self._cdp_url = cdp_url
        self._model = model
        self._max_steps = max_steps
        self._flow_cache = flow_cache
        self._flows_dir = flows_dir
        self._state: Optional[dict] = None

    def init(self) -> None:
        if self._ops is None:
            self._ops = _LiveJevOps(self._cdp_url, self._model, flow_cache=self._flow_cache, flows_dir=self._flows_dir)

    def _o(self) -> JevOps:
        if self._ops is None:
            raise RuntimeError("JevDriver not initialized — call init() first")
        return self._ops

    async def _do_goto(self, url: str) -> None:
        self._o().start(url)
        self._url = self._o().current_url() or url

    async def _do_fill_field(self, field_desc: FieldDescriptor, value: str) -> None:
        self._o().fill(field_desc.label or field_desc.name, value)

    def current_url(self) -> str:
        try:
            return self._o().current_url() or self._url
        except Exception:
            return self._url

    def model_calls(self) -> int:
        """SPE-229: paid model.choose calls so far (0 for non-live ops)."""
        return getattr(self._o(), "model_calls", 0)

    def probe_coverage(self) -> dict:
        """SPE-229: run the key-free DOM probe on the current page (live ops only).
        Returns the raw dict for coverage.DomProbe; {} if unavailable."""
        from .coverage import PROBE_JS
        b = getattr(self._o(), "_b", None)
        if b is None:
            return {}
        try:
            return b.evaluate(PROBE_JS) or {}
        except Exception:
            return {}

    async def search(self, query: str) -> None:
        self._o().act_goal(f'Search the site for "{query}" and open the results.', self.allowlist)

    async def observe_products(self) -> list[ProductCandidate]:
        # product_url/cart_url path: the current page IS the product; synthetic candidate.
        url = self.current_url()
        return [ProductCandidate(ref=url, title="product", price=0, currency="USD", url=url)]

    async def add_to_cart(self, ref: str) -> None:
        # No-op: the single drive() in goto_checkout adds to cart + reaches checkout.
        pass

    async def goto_checkout(self) -> None:
        final = self._o().drive(
            "Add the product to the bag, then open the bag and go to the merchant's first-party checkout page. "
            "When the checkout page (shipping/contact/payment) is shown, you are DONE. Do not fill fields or pay.",
            ["checkout", "payment", "shipping"],
            self.allowlist,
            self._max_steps,
            must_reach=True,  # SPE-228: don't quit before actually reaching checkout
        )
        self._url = final
        # Safety (SPE-221): only extract/gate if we actually reached a checkout
        # page. If the drive stalled (e.g. still on the product page), do NOT read
        # a total off the wrong page — leave state empty so the orchestrator pauses.
        self._reached_checkout = any(s in final.lower() for s in ("checkout", "/payment", "shipping"))
        self._state = self._o().extract() if self._reached_checkout else {}

    async def advance_to_final_total(self) -> None:
        # Drive from the filled address to the payment step so the final total
        # (incl. shipping/tax) is visible, then refresh the cached payment methods.
        if getattr(self, "_reached_checkout", True) is False:
            return
        self._o().advance_total(self.allowlist)
        try:
            self._state = self._o().extract()
        except Exception:
            pass

    async def required_fields(self) -> list[FieldDescriptor]:
        data = self._state if self._state is not None else self._o().extract()
        return [
            FieldDescriptor(name=_s(f.get("name")) or _s(f.get("label")), label=_s(f.get("label")) or None, required=True, pref_key=_s(f.get("pref_key")) or None)
            for f in data.get("required_fields", [])
        ]

    async def fill_fields(self, pairs: list[tuple[FieldDescriptor, str]]) -> None:
        for field_desc, _ in pairs:
            self._guard_field(field_desc)  # no-PAN, per field, before any typing
        for field_desc, value in pairs:
            self._o().fill(field_desc.label or field_desc.name, value)

    async def list_payment_methods(self) -> list[PaymentMethod]:
        # SPE-224: DOM/actions-based detection first (frame-aware, catches wallets
        # the LLM missed). Fall back to the cached LLM read only if DOM finds none.
        dom_methods: list[dict] = []
        try:
            dom_methods = self._o().read_payment_methods()
        except Exception:
            dom_methods = []
        methods = dom_methods
        if not methods:
            data = self._state if self._state is not None else self._o().extract()
            methods = data.get("payment_methods", [])
        return [PaymentMethod(ref=_s(m.get("label")) or f"pm-{i}", kind=_KINDS.get(_s(m.get("kind")), "other"), label=_s(m.get("label")) or _s(m.get("kind"))) for i, m in enumerate(methods)]

    async def select_payment_method(self, ref: str) -> None:
        self._o().act_goal(f"Select the payment method: {ref}. Do not submit or pay.", self.allowlist)

    async def extract_order_summary(self) -> OrderSummary:
        # If we never confirmed a checkout page, return total 0 so the orchestrator
        # pauses (NEEDS_MANUAL) instead of gating on a wrong-page amount.
        if getattr(self, "_reached_checkout", True) is False:
            return OrderSummary(merchant_domain=_host(self.current_url()), currency="USD", total=0, line_items=[])
        data = self._state if self._state is not None else self._o().extract()
        # SPE-221/223: the gate's amount must be the CURRENT (post-fills) total, read
        # fresh from two independent sources — deterministic DOM + a fresh LLM read —
        # and used only when they agree. line_items/fields/methods come from the
        # reach-time cache; only the total is re-read fresh here.
        from .total_extract import detect_currency, parse_money_to_minor
        dom = None
        try:
            dom = self._o().read_total()
        except Exception:
            dom = None
        llm_major = None
        try:
            llm_major = self._o().read_total_llm()
        except Exception:
            llm_major = None
        dom_total = parse_money_to_minor(_s(dom.get("amount"))) if dom and dom.get("amount") else None
        llm_total = _minor(llm_major) if llm_major else (_minor(data.get("total")) or None)
        currency = ""
        if dom and dom.get("amount"):
            currency = detect_currency(_s(dom.get("currency")) + " " + _s(dom.get("amount")) + " " + _s(dom.get("label"))) or ""
        # Confident-or-pause (SPE-221): two independent reads (deterministic DOM +
        # LLM). Use the amount only when they agree (within ~3%); otherwise return 0
        # so the orchestrator pauses to the human rather than gate on a guess.
        total = 0
        if dom_total and llm_total:
            if abs(dom_total - llm_total) <= max(50, int(0.03 * max(dom_total, llm_total))):
                total = dom_total  # agree -> trust the deterministic read
            else:
                total = 0          # disagree -> NEEDS_MANUAL
        elif dom_total:
            total = dom_total
        elif llm_total:
            total = llm_total
        if os.environ.get("FONDACO_DEBUG"):
            import sys
            print(f"[jev-total] dom={dom_total} llm={llm_total} -> total={total} currency={currency!r}", file=sys.stderr)
        return OrderSummary(
            merchant_domain=_host(self.current_url()),  # real host = safety signal (advisory model domain ignored)
            currency=currency or _s(data.get("currency")) or "USD",
            total=total,
            line_items=[OrderLineItem(title=_s(li.get("title")), qty=int(li.get("qty") or 1), amount=_minor(li.get("amount"))) for li in data.get("line_items", [])],
        )

    async def submit_payment(self) -> None:
        self._o().act_goal("Place the order / confirm payment using the selected native payment method.", self.allowlist)

    async def settlement_signal(self) -> SettlementSignal:
        d = self._o().settlement()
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
        if self._ops is not None:
            self._o().close()


# ---- live jev mechanics (imported only when actually driving) --------------

class _LiveJevOps:
    def __init__(self, cdp_url: str, model: Optional[str], flow_cache: bool = True, flows_dir: Optional[str] = None) -> None:
        _load_dotenv()
        os.environ.setdefault("BU_CDP_URL", cdp_url)
        self._model = model or os.environ.get("TEXT_MODEL", "google/gemini-2.5-flash-lite")
        self._b = None
        from .flow_cache import FlowCache
        self._cache = FlowCache(flows_dir, enabled=flow_cache)
        self._domain = ""
        self.model_calls = 0  # SPE-229: count paid model.choose calls for coverage

    def _browser(self, url: Optional[str] = None):
        import jev_ultrafast as j
        if self._b is None:
            self._b = j.Browser(url or "about:blank")
        return self._b

    def start(self, url: str) -> None:
        import jev_ultrafast as j
        self._b = j.Browser(url)
        self._domain = _host(url)  # flow cache key
        time.sleep(1.5)

    def _click_through(self, action: dict) -> None:
        r = action.get("rect"); node = action.get("node")
        if not r or not isinstance(node, int):
            return
        cx = r["x"] + r["w"] / 2; cy = r["y"] + r["h"] / 2
        try:
            self._b.evaluate(
                "(() => { const t=window.__jevFast&&window.__jevFast.nodes.get(%d); if(!t)return; "
                "for(let i=0;i<8;i++){const el=document.elementFromPoint(%f,%f); "
                "if(!el||el===t||t.contains(el)||el.contains(t))break; el.style.pointerEvents='none';} })()" % (node, cx, cy)
            )
        except Exception:
            pass

    def drive(self, goal: str, stop_substrings: list[str], allowlist: list[str], max_steps: int, must_reach: bool = False) -> str:
        from jev_ultrafast.browser import StalePage
        from jev_ultrafast.model import choose
        from .flow_cache import flow_signature, goal_key, match_action
        history: list[dict] = []
        stale = 0
        escalations = 0
        cur_goal = goal
        for _ in range(max_steps):
            page = self._b.observe(screenshot=False)
            url = page["url"]
            if any(s in url for s in stop_substrings):
                return url
            assert_navigation_allowed(url, allowlist)  # choke point #1, in-loop (replayed or not)
            sig = flow_signature(url, page["actions"], goal_key(cur_goal))
            cached = self._cache.get(self._domain, sig)
            op = None
            action = None
            from_cache = False
            done_choice = None
            if cached:  # SPE-215: replay the learned step, no model.choose call
                op = cached.get("operation")
                if op in ("DONE", "BLOCKED"):
                    done_choice = op
                elif op in ("SCROLL_DOWN", "WAIT"):
                    from_cache = True
                else:
                    action = match_action(page["actions"], cached)
                    from_cache = action is not None
            if not from_cache and done_choice is None:
                self.model_calls += 1
                dec = choose(page, cur_goal, history)
                choice, op = dec["choice"], dec["operation"]
                if choice in ("DONE", "BLOCKED"):
                    done_choice = choice
                else:
                    action = next((a for a in page["actions"] if a["id"] == choice), None)
                    self._cache.put(self._domain, sig, {"operation": op, "label": (action.get("label") if action else ""), "kind": (action.get("kind") if action else None)})
            if done_choice is not None:
                # SPE-228: don't accept a premature DONE/BLOCKED when we must reach a
                # target (e.g. checkout). Escalate the goal and keep driving.
                if must_reach and not any(s in url for s in stop_substrings):
                    escalations += 1
                    if escalations > 3:
                        return url
                    # SPE-228: the model is stuck. The add-to-cart button is often
                    # in the DOM but hidden from the visible action space, so click
                    # it directly (generic, by text) before re-prompting.
                    try:
                        self._b.evaluate(_ADD_TO_CART_JS)
                        time.sleep(1.0)
                    except Exception:
                        pass
                    cur_goal = goal + ("\n\nIMPORTANT: You have NOT reached the checkout page yet. Do NOT choose DONE. "
                                       "Dismiss any popup, ADD THE PRODUCT TO THE CART/BAG, open the cart, and click checkout.")
                    try:
                        self._b.evaluate("window.scrollBy(0, 500)")
                    except Exception:
                        pass
                    history = []
                    continue
                self._cache.put(self._domain, sig, {"operation": done_choice})
                return url
            if os.environ.get("FONDACO_DEBUG"):
                import sys
                print(f"[flow] {'REPLAY' if from_cache else 'choose'} op={op} label={(action or {}).get('label', '') if action else ''!r}", file=sys.stderr)
            try:
                if op == "SCROLL_DOWN":
                    self._b.evaluate("window.scrollBy(0, 700)")
                elif op == "WAIT":
                    time.sleep(0.6)
                elif action:
                    if action.get("kind") in ("click", "fill"):
                        self._click_through(action)
                    self._b.act(action, page, text=("" if action.get("kind") == "fill" else None))
                    time.sleep(0.7)  # settle
                history.append({"action": action.get("label") if action else op, "kind": action.get("kind") if action else op, "text": None, "page_changed": True})
                stale = 0
            except StalePage:
                stale += 1
                if stale >= 5:
                    return self._b.observe(screenshot=False)["url"]
                time.sleep(0.3)
        return self._b.observe(screenshot=False)["url"]

    def act_goal(self, goal: str, allowlist: list[str]) -> None:
        self.drive(goal, ["__never__"], allowlist, 4)

    def advance_total(self, allowlist: list[str]) -> None:
        # Continue the checkout until the final total is shown (select a shipping
        # method if asked), stopping before payment. No stop-url: run a few steps.
        self.drive(
            "Continue the checkout toward the payment step: if asked, click 'Continue to shipping' and select the "
            "cheapest/default shipping method, and 'Continue to payment', so the FINAL order total including shipping "
            "and tax is shown. STOP at the payment step. Do not enter card details or pay.",
            ["__never__"],
            allowlist,
            6,
        )

    def fill(self, label: str, value: str) -> None:
        from jev_ultrafast.browser import StalePage
        for _ in range(3):
            page = self._b.observe(screenshot=False)
            action = next((a for a in page["actions"] if a.get("kind") == "fill" and label.lower() in (a.get("label", "").lower())), None)
            if action is None:
                return
            try:
                self._click_through(action)
                self._b.act(action, page, text=value)
                time.sleep(0.3)
                return
            except StalePage:
                time.sleep(0.3)

    def read_total(self) -> Optional[dict]:
        from .total_extract import TOTAL_JS
        try:
            return self._b.evaluate(TOTAL_JS)
        except Exception:
            return None

    def read_payment_methods(self) -> list[dict]:
        from .payment_extract import PAYMENT_JS, methods_from_actions, normalize_methods
        # Scroll to top so the express-checkout wallets (often above the fold) render.
        try:
            self._b.evaluate("window.scrollTo(0, 0)")
            time.sleep(0.4)
        except Exception:
            pass
        dom: list = []
        try:
            dom = self._b.evaluate(PAYMENT_JS) or []  # whole-document (sees iframes)
        except Exception:
            dom = []
        obs = methods_from_actions(self._b.observe(screenshot=False).get("actions", []))
        return normalize_methods(list(dom) + obs)

    def read_total_llm(self) -> Optional[float]:
        page = self._b.observe(screenshot=False)
        text = (page.get("text") or "")[:4000]
        prompt = ("Return STRICT JSON {\"total\": <number>} where total is the FINAL order grand total shown on this "
                  "checkout page, as a decimal in MAJOR currency units (e.g. 17.42 for $17.42 — never cents, never a "
                  "subtotal, shipping-threshold, or savings figure).")
        try:
            d = json.loads(self._text_model(prompt, text))
            return float(d.get("total"))
        except Exception:
            return None

    def extract(self) -> dict:
        page = self._b.observe(screenshot=False)
        text = (page.get("text") or "")[:6000]
        content = self._text_model(_EXTRACT_PROMPT, f"URL: {page.get('url')}\n\n{text}")
        try:
            data = json.loads(content)
        except Exception:
            data = {}
        data.setdefault("merchant_domain", _host(page.get("url", "")))
        return data

    def settlement(self) -> dict:
        page = self._b.observe(screenshot=False)
        text = (page.get("text") or "")[:4000]
        prompt = ("Does this page confirm the order was placed/settled? Return STRICT JSON: {placed:bool, settled:bool, "
                  "reference:string, cvv_prompt:bool, declined:bool, challenge:'3ds'|'captcha'|'login'|'none'}.")
        try:
            return json.loads(self._text_model(prompt, text))
        except Exception:
            return {"placed": False}

    def _text_model(self, system: str, user: str) -> str:
        key = os.environ.get("TEXT_MODEL_API_KEY", "")
        base = os.environ.get("TEXT_MODEL_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
        body = json.dumps({
            "model": self._model, "max_tokens": 1024, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }).encode()
        req = urllib.request.Request(base + "/chat/completions", data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            out = json.loads(resp.read())
        return out["choices"][0]["message"]["content"]

    def current_url(self) -> str:
        try:
            return self._b.observe(screenshot=False)["url"] if self._b else ""
        except Exception:
            return ""

    def close(self) -> None:
        try:
            if self._b:
                self._b.close()
        except Exception:
            pass


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv  # optional
        load_dotenv()
        return
    except Exception:
        pass
    env = os.path.join(os.getcwd(), ".env")
    if os.path.exists(env):
        for line in open(env):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k, v.strip())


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
