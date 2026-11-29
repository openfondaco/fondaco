// The LIVE driver — Stagehand v4 over a local Chrome, driven by natural-language
// act()/observe()/extract(). This is the SPE-198 spike harness: the only code
// path that touches a real merchant and a real card. It is NEVER imported by the
// core or the tests (which use MockBrowserDriver) — Stagehand + zod are optional
// dependencies, imported dynamically so the core loads with zero install.
//
// It subclasses BaseBrowserDriver, so the two choke points apply unchanged:
//   - nav allowlist (goto() guard) — PLUS a route-level guard below, so an
//     in-page redirect to an off-allowlist host is aborted in code.
//   - no-PAN (fillField() guard) — the model literally cannot type a card number.
//
// The heuristics here (which button is Apple Pay, is this "order placed") are
// exactly what the live run exists to validate; they are intentionally honest
// about uncertainty (settlement defaults to placed_unconfirmed, never a fake
// "settled").
import {
  BaseBrowserDriver,
  type FieldDescriptor,
  type OrderSummary,
  type PaymentMethod,
  type ProductCandidate,
  type SettlementSignal
} from "./driver.ts";
import { assertNavigationAllowed } from "./nav-guard.ts";

// Loose structural types for the Stagehand v4 surface, so core tsc never needs
// the SDK's d.ts. Only the members we touch are declared.
interface StagehandClient {
  act(instruction: string): Promise<unknown>;
  observe(instruction?: string): Promise<{ data: Array<{ selector?: string; description?: string }> }>;
  extract(instruction: string, schema: unknown): Promise<{ data: unknown }>;
  close(): Promise<void>;
}
interface PwPage {
  goto(url: string, opts?: unknown): Promise<unknown>;
  url(): string;
  route?(pattern: string, handler: (route: PwRoute) => unknown): Promise<void>;
  waitForLoadState?(state: string, timeout?: number): Promise<void>;
  locator?(selector: string): { fill(value: string): Promise<void>; click(opts?: unknown): Promise<void> };
}
interface StagehandBrowserLike {
  context: { pages(): Promise<PwPage[]> | PwPage[]; newPage?(): Promise<PwPage> };
  close(): Promise<void>;
}
interface PwRoute {
  request(): { isNavigationRequest(): boolean; url(): string };
  abort(): Promise<void>;
  continue(): Promise<void>;
}

export interface StagehandDriverOptions {
  allowlist: string[];
  /** headful (false) so the human sees the card + completes 3DS. Default headful. */
  headless?: boolean;
  /** Reuse the user's real Chrome profile (saved cards / Apple Pay / Link). */
  userDataDir?: string;
  /** Stagehand model id, e.g. "openai/gpt-5.4-mini" or "anthropic/claude-…". */
  modelName?: string;
}

const NATIVE_HINTS: Array<{ kind: PaymentMethod["kind"]; re: RegExp }> = [
  { kind: "apple-pay", re: /apple\s*pay/i },
  { kind: "link", re: /\blink\b|shop\s*pay/i },
  { kind: "paypal", re: /paypal/i },
  { kind: "saved-card", re: /(saved|use|google\s*pay).*(card|pay|•{2,}|ending)|google\s*pay/i }
];

export class StagehandDriver extends BaseBrowserDriver {
  private client?: StagehandClient;
  private browser?: StagehandBrowserLike;
  private pg?: PwPage;
  private z?: (x: unknown) => unknown;
  private readonly opts: StagehandDriverOptions;

  constructor(opts: StagehandDriverOptions) {
    super(opts.allowlist);
    this.opts = opts;
  }

  private page(): PwPage {
    if (!this.pg) throw new Error("StagehandDriver not initialized — call init() first");
    return this.pg;
  }
  private sh(): StagehandClient {
    if (!this.client) throw new Error("StagehandDriver not initialized — call init() first");
    return this.client;
  }

  /** Launch a local Chrome, create the Stagehand client, install the nav guard. */
  async init(): Promise<void> {
    const sh = (await import("@browserbasehq/stagehand")) as unknown as {
      localBrowser: { launch(o: { userDataDir?: string; headless?: boolean }): Promise<StagehandBrowserLike> };
      Stagehand: { create(c: { browser: StagehandBrowserLike; model: { modelName: string; apiKey?: string } }): Promise<StagehandClient> };
    };
    const zod = (await import("zod")) as unknown as { z: (x: unknown) => unknown } & Record<string, unknown>;
    this.z = (zod.z ?? zod) as (x: unknown) => unknown;

    const modelName = this.opts.modelName ?? "openai/gpt-5.4-mini";
    const apiKey = modelName.startsWith("anthropic/") ? process.env.ANTHROPIC_API_KEY : process.env.OPENAI_API_KEY;

    this.browser = await sh.localBrowser.launch({ userDataDir: this.opts.userDataDir, headless: this.opts.headless ?? false });
    this.client = await sh.Stagehand.create({ browser: this.browser, model: { modelName, apiKey } });

    const pages = await this.browser.context.pages();
    this.pg = pages[0] ?? (this.browser.context.newPage ? await this.browser.context.newPage() : undefined);
    if (!this.pg) throw new Error("Stagehand launched but no page is available");
    await this.installNavGuard();
  }

  /** Choke point #1 at the network layer: abort any top-level navigation off the allowlist. */
  private async installNavGuard(): Promise<void> {
    const page = this.page();
    if (typeof page.route !== "function") return;
    await page.route("**/*", async (route) => {
      const req = route.request();
      if (!req.isNavigationRequest()) return route.continue();
      try {
        assertNavigationAllowed(req.url(), this.allowlist);
        return route.continue();
      } catch {
        console.error(`[nav-guard] BLOCKED off-allowlist navigation → ${req.url()}`);
        return route.abort();
      }
    });
  }

  protected async _doGoto(url: string): Promise<void> {
    await this.page().goto(url, { waitUntil: "domcontentloaded" });
    await this.settle();
    await this.dismissOverlays(); // generic: clear consent/region popups that block the first click
  }

  /** Wait for the page to quiesce after a navigation / SPA transition. */
  private async settle(delayMs = 900): Promise<void> {
    try {
      await this.page().waitForLoadState?.("load", 8000);
    } catch {
      /* best effort */
    }
    await new Promise((r) => setTimeout(r, delayMs));
  }

  /**
   * Generic overlay handling — the "evaluate and decide" step for the junk that
   * sits over the first interaction on almost every merchant: cookie/consent
   * banners, country/region choosers, newsletter/promo modals. We OBSERVE for
   * them (so it works on any site, iframes included) and dismiss the most
   * privacy-preserving / least-committal option. No merchant-specific selectors.
   */
  private async dismissOverlays(maxRounds = 2): Promise<void> {
    for (let round = 0; round < maxRounds; round++) {
      const clicked = await this.clickObserved(
        "a button that dismisses an overlay blocking the page: a cookie banner's reject/necessary-only/accept button, " +
          "a country or region chooser's confirm or close button, or a newsletter/promo modal's close (X) button. " +
          "Only the single most relevant dismiss control; nothing that navigates away."
      );
      if (!clicked) return;
      await this.settle(400);
    }
  }

  protected async _doFillField(field: FieldDescriptor, value: string): Promise<void> {
    // Prefer a precise locator fill when we have a selector; else natural language.
    if (field.selector && typeof this.page().locator === "function") {
      await this.page().locator!(field.selector).fill(value);
      return;
    }
    await this.sh().act(`Fill the "${field.label ?? field.name}" field with "${value}"`);
  }

  // Stagehand v4's page.url() is async (RPC); currentUrl() must stay sync per the
  // BrowserDriver contract, so we return a cached value refreshed by resolveUrl().
  override currentUrl(): string {
    return this.url;
  }

  private async resolveUrl(): Promise<string> {
    try {
      const u = await Promise.resolve(this.page().url() as unknown as string | Promise<string>);
      if (typeof u === "string" && u) this.url = u;
    } catch {
      /* keep the last known url */
    }
    return this.url;
  }

  async search(query: string): Promise<void> {
    await this.sh().act(`Search the site for "${query}" and submit the search`);
  }

  async observeProducts(): Promise<ProductCandidate[]> {
    const { data } = await this.sh().extract(
      "List the product results on this page: title, price (minor units integer), currency (ISO 4217), variant, url.",
      this.productsSchema()
    );
    const items = coerceArray((data as Record<string, unknown>)?.products ?? data);
    return items.map((it, i) => ({
      ref: str(it.url) || `result-${i}`,
      title: str(it.title),
      price: int(it.price),
      currency: str(it.currency) || "USD",
      variant: it.variant ? str(it.variant) : undefined,
      url: it.url ? str(it.url) : undefined
    }));
  }

  async addToCart(ref: string): Promise<void> {
    if (/^https?:\/\//i.test(ref)) await this.goto(ref); // guarded; settles + clears overlays
    await this.dismissOverlays();
    // Some products need a size/variant chosen first — pick an available one if present (no-op otherwise).
    await this.clickObserved("an available size, variant, or required option that must be selected before adding to cart");
    if (!(await this.clickObserved("the add to cart / add to bag / buy button for this product"))) {
      await this.sh().act("Add this product to the cart or bag");
    }
    await this.settle();
    await this.dismissOverlays();
  }

  async gotoCheckout(): Promise<void> {
    await this.dismissOverlays();
    // A cart drawer frequently opens on add-to-cart — try to proceed to checkout
    // directly first; otherwise open the cart (icon/link) then proceed. All via
    // observe→click, so it works on any storefront, not one merchant.
    if (await this.tryReachCheckout()) return;
    await this.clickObserved("the cart or shopping-bag button/icon that opens the cart or basket");
    await this.settle();
    await this.dismissOverlays();
    await this.tryReachCheckout();
    await this.resolveUrl();
  }

  /** Click whatever proceeds toward payment and confirm we actually navigated. Returns true if on a checkout URL. */
  private async tryReachCheckout(): Promise<boolean> {
    if (!(await this.clickObserved("the primary checkout button that proceeds to the shipping/payment step"))) {
      await this.sh().act("Click the button that proceeds to checkout");
    }
    await this.waitForUrl(/checkout|payment|shipping/i, 10000);
    await this.settle();
    return /checkout|payment|shipping/i.test(await this.resolveUrl());
  }

  /** Observe an element, then click its real selector directly. Returns true if clicked. */
  private async clickObserved(description: string): Promise<boolean> {
    try {
      const { data } = await this.sh().observe(description);
      const selector = data?.[0]?.selector;
      const tag = description.slice(0, 32);
      if (selector && typeof this.page().locator === "function") {
        console.error(`[click] "${tag}…" → ${selector} @ ${this.currentUrl()}`);
        await this.page().locator!(selector).click();
        return true;
      }
      console.error(`[click] "${tag}…" → no element found @ ${this.currentUrl()}`);
    } catch (e) {
      console.error(`[click] error: ${(e as Error).message}`);
    }
    return false;
  }

  /** Poll the live (async) url until it matches, or timeout (checkout navs are async). */
  private async waitForUrl(re: RegExp, timeoutMs: number): Promise<void> {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (re.test(await this.resolveUrl())) return;
      await new Promise((r) => setTimeout(r, 400));
    }
  }

  async requiredFields(): Promise<FieldDescriptor[]> {
    const { data } = await this.sh().observe("Find every required shipping and contact input field on this checkout form");
    return (data ?? []).map((o) => {
      const name = (o.description ?? o.selector ?? "field").toLowerCase();
      return { name, label: o.description, selector: o.selector, required: true, prefKey: guessPrefKey(name) };
    });
  }

  async listPaymentMethods(): Promise<PaymentMethod[]> {
    const { data } = await this.sh().observe(
      "Find all payment options: Apple Pay, Shop Pay, Google Pay, PayPal, Link, saved cards, or a raw card-number form"
    );
    return (data ?? []).map((o, i) => {
      const text = `${o.description ?? ""} ${o.selector ?? ""}`;
      const native = NATIVE_HINTS.find((h) => h.re.test(text));
      const kind: PaymentMethod["kind"] = native ? native.kind : /card\s*number|\bpan\b/i.test(text) ? "raw-pan-form" : "other";
      return { ref: o.selector ?? `pm-${i}`, kind, label: o.description ?? kind };
    });
  }

  async selectPaymentMethod(ref: string): Promise<void> {
    await this.sh().act(`Select the payment method: ${ref}`);
  }

  async extractOrderSummary(): Promise<OrderSummary> {
    const { data } = await this.sh().extract(
      "Extract the order summary: merchantDomain, currency (ISO 4217), total (grand total minor units integer), and lineItems (title, qty, amount minor units).",
      this.summarySchema()
    );
    const raw = (data ?? {}) as Record<string, unknown>;
    return {
      merchantDomain: str(raw.merchantDomain) || hostOfSafe(this.currentUrl()),
      currency: str(raw.currency) || "USD",
      total: int(raw.total),
      lineItems: coerceArray(raw.lineItems).map((li) => ({ title: str(li.title), qty: int(li.qty) || 1, amount: int(li.amount) }))
    };
  }

  async submitPayment(): Promise<void> {
    // The human authenticates here (taps the native sheet / completes 3DS).
    await this.sh().act("Place the order / confirm payment using the selected native payment method");
  }

  async settlementSignal(): Promise<SettlementSignal> {
    const { data } = await this.sh().extract(
      "Does this page confirm the order was placed and settled? Return: placed (bool), settled (bool), reference (string), cvvPrompt (bool), declined (bool), challenge ('3ds'|'captcha'|'login'|'none').",
      this.settlementSchema()
    );
    const raw = (data ?? {}) as Record<string, unknown>;
    if (raw.cvvPrompt) return { status: "cvv_required" };
    if (raw.challenge && raw.challenge !== "none") return { status: "challenge", kind: raw.challenge as "3ds" | "captcha" | "login" };
    if (raw.declined) return { status: "failed", reason: "payment declined on page" };
    if (raw.settled && raw.reference) return { status: "settled", reference: str(raw.reference) };
    // DOM "placed" is NOT settlement. Be honest so Q1 is answered truthfully.
    if (raw.placed) return { status: "placed_unconfirmed" };
    return { status: "failed", reason: "no order confirmation detected" };
  }

  async close(): Promise<void> {
    await this.client?.close().catch(() => {});
    await this.browser?.close().catch(() => {});
  }

  // --- zod schemas built lazily (zod is an optional dep) ---
  // NB: OpenAI strict structured-output mode requires EVERY property to be in
  // `required` (no optional fields). So all fields are required; the model fills
  // "" / 0 / "none" when a value is absent, and our coercers tolerate that.
  private productsSchema(): unknown {
    const z = this.z as any;
    return z.object({
      products: z.array(
        z.object({ title: z.string(), price: z.number(), currency: z.string(), variant: z.string(), url: z.string() })
      )
    });
  }
  private summarySchema(): unknown {
    const z = this.z as any;
    return z.object({
      merchantDomain: z.string(),
      currency: z.string(),
      total: z.number(),
      lineItems: z.array(z.object({ title: z.string(), qty: z.number(), amount: z.number() }))
    });
  }
  private settlementSchema(): unknown {
    const z = this.z as any;
    return z.object({
      placed: z.boolean(),
      settled: z.boolean(),
      reference: z.string(),
      cvvPrompt: z.boolean(),
      declined: z.boolean(),
      challenge: z.string()
    });
  }
}

// --- tiny tolerant coercers (the model returns loosely-shaped JSON) ---------
function coerceArray(value: unknown): Array<Record<string, unknown>> {
  if (Array.isArray(value)) return value.filter((v) => typeof v === "object" && v !== null) as Array<Record<string, unknown>>;
  if (value && typeof value === "object") {
    for (const v of Object.values(value)) if (Array.isArray(v)) return v as Array<Record<string, unknown>>;
  }
  return [];
}
function str(value: unknown): string {
  return typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
}
function int(value: unknown): number {
  const n = typeof value === "number" ? value : Number.parseInt(str(value).replace(/[^0-9]/g, ""), 10);
  return Number.isFinite(n) ? Math.trunc(n) : 0;
}
function hostOfSafe(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}
function guessPrefKey(name: string): string | undefined {
  if (/e-?mail/.test(name)) return "contact.email";
  if (/phone|tel/.test(name)) return "contact.phone";
  if (/full.?name|^name|recipient/.test(name)) return "shipping.name";
  if (/address\s*1|address line 1|street|\bline1\b|^address$/.test(name)) return "shipping.line1";
  if (/address\s*2|line2|apt|suite|unit/.test(name)) return "shipping.line2";
  if (/city|town/.test(name)) return "shipping.city";
  if (/zip|postal|post.?code/.test(name)) return "shipping.postal_code";
  if (/state|province|region|county/.test(name)) return "shipping.state";
  if (/country/.test(name)) return "shipping.country";
  return undefined;
}
