// The LIVE driver — Stagehand v3+ over a local Chrome, driven by natural-language
// act()/observe()/extract(). This is the SPE-198 spike harness: the only code
// path that touches a real merchant and a real card. It is NEVER imported by the
// core or the tests (which use MockBrowserDriver) — Stagehand is an optional
// dependency, imported dynamically here so the core loads with zero install.
//
// It subclasses BaseBrowserDriver, so the two choke points apply unchanged:
//   - nav allowlist (goto() guard) — PLUS a Playwright route-level guard below,
//     so an in-page redirect to an off-allowlist host is aborted in code.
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

/** The slice of the Stagehand API we use, typed loosely so core tsc never needs the SDK's d.ts. */
interface StagehandLike {
  init(): Promise<unknown>;
  close(): Promise<void>;
  page: StagehandPage;
}
interface StagehandPage {
  goto(url: string, opts?: unknown): Promise<unknown>;
  url(): string;
  act(instruction: string): Promise<unknown>;
  observe(instruction?: string): Promise<Array<{ description?: string; selector?: string }>>;
  extract(instruction: string): Promise<unknown>;
  on(event: string, handler: (...args: unknown[]) => unknown): void;
  route?(pattern: string, handler: (route: PwRoute) => unknown): Promise<void>;
}
interface PwRoute {
  request(): { isNavigationRequest(): boolean; url(): string; frame?(): unknown };
  abort(): Promise<void>;
  continue(): Promise<void>;
}

export interface StagehandDriverOptions {
  allowlist: string[];
  /** headful so the human can see the card + complete 3DS. Default true. */
  headless?: boolean;
  /** Reuse the user's real Chrome profile (saved cards / Apple Pay / Link). */
  userDataDir?: string;
  modelName?: string;
  /** inject a prebuilt Stagehand (tests/alt transports); otherwise one is constructed. */
  stagehand?: StagehandLike;
}

const NATIVE_HINTS: Array<{ kind: PaymentMethod["kind"]; re: RegExp }> = [
  { kind: "apple-pay", re: /apple\s*pay/i },
  { kind: "link", re: /\blink\b/i },
  { kind: "paypal", re: /paypal/i },
  { kind: "saved-card", re: /(saved|use).*(card|•{2,}|ending)/i }
];

export class StagehandDriver extends BaseBrowserDriver {
  private sh?: StagehandLike;
  private readonly opts: StagehandDriverOptions;

  constructor(opts: StagehandDriverOptions) {
    super(opts.allowlist);
    this.opts = opts;
    if (opts.stagehand) this.sh = opts.stagehand;
  }

  private page(): StagehandPage {
    if (!this.sh) throw new Error("StagehandDriver not initialized — call init() first");
    return this.sh.page;
  }

  /** Launch Chrome and install the route-level navigation guard. */
  async init(): Promise<void> {
    if (!this.sh) {
      const { Stagehand } = (await import("@browserbasehq/stagehand")) as unknown as {
        Stagehand: new (config: Record<string, unknown>) => StagehandLike;
      };
      this.sh = new Stagehand({
        env: "LOCAL",
        headless: this.opts.headless ?? false,
        localBrowserLaunchOptions: this.opts.userDataDir ? { userDataDir: this.opts.userDataDir } : undefined,
        modelName: this.opts.modelName
      });
    }
    await this.sh.init();
    await this.installNavGuard();
  }

  /** Choke point #1, enforced at the network layer: abort any top-level navigation off the allowlist. */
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
        return route.abort();
      }
    });
  }

  protected async _doGoto(url: string): Promise<void> {
    await this.page().goto(url, { waitUntil: "domcontentloaded" });
  }

  protected async _doFillField(field: FieldDescriptor, value: string): Promise<void> {
    const label = field.label ?? field.name;
    await this.page().act(`Fill the "${label}" field with "${value}"`);
  }

  override currentUrl(): string {
    try {
      return this.sh ? this.page().url() : this.url;
    } catch {
      return this.url;
    }
  }

  async search(query: string): Promise<void> {
    await this.page().act(`Search the site for "${query}" and submit the search`);
  }

  async observeProducts(): Promise<ProductCandidate[]> {
    const raw = await this.page().extract(
      "List the product search results as JSON: an array of {title, price (in minor units, integer), currency (ISO 4217), variant, url}."
    );
    const items = coerceArray(raw);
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
    if (/^https?:\/\//i.test(ref)) await this.goto(ref); // guarded
    await this.page().act("Add this product to the cart");
  }

  async gotoCheckout(): Promise<void> {
    await this.page().act("Proceed to checkout");
    this.url = this.currentUrl();
  }

  async requiredFields(): Promise<FieldDescriptor[]> {
    const observed = await this.page().observe("Find every required shipping and contact input field on this checkout form");
    return observed.map((o) => {
      const name = (o.description ?? o.selector ?? "field").toLowerCase();
      return { name, label: o.description, selector: o.selector, required: true, prefKey: guessPrefKey(name) };
    });
  }

  async listPaymentMethods(): Promise<PaymentMethod[]> {
    const observed = await this.page().observe("Find all available payment method buttons or options (Apple Pay, Link, PayPal, saved cards, or a card-number form)");
    return observed.map((o, i) => {
      const text = `${o.description ?? ""} ${o.selector ?? ""}`;
      const native = NATIVE_HINTS.find((h) => h.re.test(text));
      const kind: PaymentMethod["kind"] = native ? native.kind : /card\s*number|\bpan\b/i.test(text) ? "raw-pan-form" : "other";
      return { ref: o.selector ?? `pm-${i}`, kind, label: o.description ?? kind };
    });
  }

  async selectPaymentMethod(ref: string): Promise<void> {
    await this.page().act(`Select the payment method: ${ref}`);
  }

  async extractOrderSummary(): Promise<OrderSummary> {
    const raw = (await this.page().extract(
      "Extract the order summary as JSON: {merchantDomain, currency (ISO 4217), total (grand total in minor units, integer), lineItems: [{title, qty, amount (minor units)}]}."
    )) as Record<string, unknown>;
    return {
      merchantDomain: str(raw?.merchantDomain) || hostOfSafe(this.currentUrl()),
      currency: str(raw?.currency) || "USD",
      total: int(raw?.total),
      lineItems: coerceArray(raw?.lineItems).map((li) => ({ title: str(li.title), qty: int(li.qty) || 1, amount: int(li.amount) }))
    };
  }

  async submitPayment(): Promise<void> {
    // The human authenticates here (taps the native sheet / completes 3DS).
    await this.page().act("Place the order / confirm payment using the selected native payment method");
  }

  async settlementSignal(): Promise<SettlementSignal> {
    const raw = (await this.page().extract(
      "Does this page confirm the order with a settlement/confirmation/order reference? Return JSON {placed: boolean, settled: boolean, reference, cvvPrompt: boolean, declined: boolean, challenge: '3ds'|'captcha'|'login'|null}."
    )) as Record<string, unknown>;
    if (raw?.cvvPrompt) return { status: "cvv_required" };
    if (raw?.challenge) return { status: "challenge", kind: raw.challenge as "3ds" | "captcha" | "login" };
    if (raw?.declined) return { status: "failed", reason: "payment declined on page" };
    if (raw?.settled && raw?.reference) return { status: "settled", reference: str(raw.reference) };
    // DOM "placed" is NOT settlement. Be honest: the live spike reports this so
    // Q1 is answered truthfully rather than with a fake success.
    if (raw?.placed) return { status: "placed_unconfirmed" };
    return { status: "failed", reason: "no order confirmation detected" };
  }

  async close(): Promise<void> {
    await this.sh?.close();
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
  if (/state|province|region/.test(name)) return "shipping.state";
  if (/country/.test(name)) return "shipping.country";
  return undefined;
}
