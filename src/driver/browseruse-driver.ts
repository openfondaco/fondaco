// The `browseruse` engine (jev) — a pluggable BrowserDriver backed by a Python
// browser-use sidecar. Chosen as a second engine after the SPE-198 spike showed
// browser-use's full-DOM / injected-JS element detection drives portal/drawer
// SPAs (and reaches first-party hosted checkout past third-party wallet
// redirects) where the accessibility-snapshot engine could not.
//
// It extends BaseBrowserDriver, so the nav-allowlist and no-PAN guards are
// enforced HERE, in TypeScript, before any action crosses to Python. The sidecar
// only executes already-guarded actions. The core + tests never import this; it
// is an optional edge that requires Python + browser-use installed.
import { spawn, type ChildProcessByStdio } from "node:child_process";
import type { Readable, Writable } from "node:stream";
import { createInterface, type Interface } from "node:readline";
import {
  BaseBrowserDriver,
  type FieldDescriptor,
  type OrderSummary,
  type PaymentMethod,
  type PaymentMethodKind,
  type ProductCandidate,
  type SettlementSignal
} from "./driver.ts";

export interface BrowserUseDriverOptions {
  allowlist: string[];
  headless?: boolean;
  /** python interpreter that has browser-use installed. */
  pythonPath?: string;
  /** path to sidecar/browseruse_sidecar.py */
  scriptPath?: string;
  /** browser-use model id, e.g. "gpt-5.4". */
  modelName?: string;
  /**
   * Test seam: when provided, RPCs go here instead of spawning the Python
   * sidecar, so the TS mapping + guards can be unit-tested with zero install.
   */
  rpcHandler?: (method: string, params: Record<string, unknown>) => Promise<Record<string, unknown>>;
}

const KIND_MAP: Record<string, PaymentMethodKind> = {
  "apple-pay": "apple-pay",
  "shop-pay": "shop-pay",
  "google-pay": "google-pay",
  paypal: "paypal",
  link: "link",
  "saved-card": "saved-card",
  "raw-pan-form": "raw-pan-form",
  other: "other"
};

export class BrowserUseDriver extends BaseBrowserDriver {
  private readonly opts: BrowserUseDriverOptions;
  private proc?: ChildProcessByStdio<Writable, Readable, null>;
  private rl?: Interface;
  private nextId = 1;
  private readonly pending = new Map<number, { resolve: (v: unknown) => void; reject: (e: Error) => void }>();

  constructor(opts: BrowserUseDriverOptions) {
    super(opts.allowlist);
    this.opts = opts;
  }

  async init(): Promise<void> {
    if (this.opts.rpcHandler) {
      // Test / injected transport: no sidecar process.
      await this.rpc("start", { allowlist: this.allowlist, headless: this.opts.headless ?? false, model: this.opts.modelName ?? "gpt-5.4" });
      return;
    }
    const python = this.opts.pythonPath ?? "python3";
    const script = this.opts.scriptPath ?? new URL("../../sidecar/browseruse_sidecar.py", import.meta.url).pathname;
    this.proc = spawn(python, [script], { stdio: ["pipe", "pipe", "inherit"] });
    this.proc.on("exit", (code) => {
      const err = new Error(`browser-use sidecar exited (code ${code})`);
      for (const { reject } of this.pending.values()) reject(err);
      this.pending.clear();
    });
    this.rl = createInterface({ input: this.proc.stdout });
    this.rl.on("line", (line) => this.onLine(line));

    await this.rpc("start", {
      allowlist: this.allowlist,
      headless: this.opts.headless ?? false,
      model: this.opts.modelName ?? "gpt-5.4"
    });
  }

  private onLine(line: string): void {
    let msg: { id?: number; result?: unknown; error?: string };
    try {
      msg = JSON.parse(line);
    } catch {
      return; // ignore non-JSON noise on stdout
    }
    if (typeof msg.id !== "number") return;
    const waiter = this.pending.get(msg.id);
    if (!waiter) return;
    this.pending.delete(msg.id);
    if (msg.error) waiter.reject(new Error(msg.error));
    else waiter.resolve(msg.result);
  }

  private rpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    if (this.opts.rpcHandler) return this.opts.rpcHandler(method, params);
    if (!this.proc) throw new Error("BrowserUseDriver not initialized — call init() first");
    const id = this.nextId++;
    const payload = JSON.stringify({ id, method, params }) + "\n";
    return new Promise<Record<string, unknown>>((resolve, reject) => {
      this.pending.set(id, { resolve: resolve as (v: unknown) => void, reject });
      this.proc!.stdin.write(payload);
    });
  }

  /** Every RPC returns current_url; keep our cached url in sync for currentUrl(). */
  private track(result: Record<string, unknown>): Record<string, unknown> {
    const u = result.current_url;
    if (typeof u === "string" && u) this.url = u;
    return result;
  }

  protected async _doGoto(url: string): Promise<void> {
    this.track(await this.rpc("goto", { url }));
  }

  protected async _doFillField(field: FieldDescriptor, value: string): Promise<void> {
    this.track(await this.rpc("fill_field", { name: field.name, label: field.label ?? field.name, value }));
  }

  async search(query: string): Promise<void> {
    this.track(await this.rpc("act", { task: `Search the site for "${query}" and open the results.` }));
  }

  async observeProducts(): Promise<ProductCandidate[]> {
    const res = this.track(await this.rpc("observe_products"));
    const products = asArray(res.products);
    return products.map((p, i) => ({
      ref: str(p.url) || `result-${i}`,
      title: str(p.title),
      price: toMinor(p.price),
      currency: str(p.currency) || "USD",
      variant: p.variant ? str(p.variant) : undefined,
      url: p.url ? str(p.url) : undefined
    }));
  }

  async addToCart(ref: string): Promise<void> {
    if (/^https?:\/\//i.test(ref)) await this.goto(ref); // guarded
    this.track(
      await this.rpc("act", {
        task: "Add this product to the cart or bag. If a size or variant must be chosen first, pick an available one."
      })
    );
  }

  async gotoCheckout(): Promise<void> {
    this.track(
      await this.rpc("act", {
        task:
          "Open the cart/bag and proceed to the merchant's OWN checkout page. If the checkout button redirects to a " +
          "third-party wallet domain (for example shop.app), do not follow it — instead navigate to the merchant's " +
          "first-party hosted checkout (for example by using its checkout URL with skip_shop_pay=true). " +
          "Stop once the checkout page (asking for shipping/contact/payment) is shown. Do not enter payment details."
      })
    );
  }

  async requiredFields(): Promise<FieldDescriptor[]> {
    const res = this.track(await this.rpc("required_fields"));
    return asArray(res.fields).map((f) => ({
      name: str(f.name) || str(f.label),
      label: f.label ? str(f.label) : undefined,
      required: f.required !== false,
      prefKey: f.pref_key ? str(f.pref_key) : undefined
    }));
  }

  async listPaymentMethods(): Promise<PaymentMethod[]> {
    const res = this.track(await this.rpc("payment_methods"));
    return asArray(res.methods).map((m, i) => ({
      ref: str(m.label) || `pm-${i}`,
      kind: KIND_MAP[str(m.kind)] ?? "other",
      label: str(m.label) || str(m.kind)
    }));
  }

  async selectPaymentMethod(ref: string): Promise<void> {
    this.track(await this.rpc("act", { task: `Select the payment method: ${ref}. Do not submit or pay.` }));
  }

  async extractOrderSummary(): Promise<OrderSummary> {
    const res = this.track(await this.rpc("order_summary"));
    return {
      merchantDomain: str(res.merchant_domain) || hostOfSafe(this.currentUrl()),
      currency: str(res.currency) || "USD",
      total: toMinor(res.total),
      lineItems: asArray(res.line_items).map((li) => ({ title: str(li.title), qty: int(li.qty) || 1, amount: toMinor(li.amount) }))
    };
  }

  async submitPayment(): Promise<void> {
    this.track(await this.rpc("act", { task: "Place the order / confirm payment using the selected native payment method." }));
  }

  async settlementSignal(): Promise<SettlementSignal> {
    const res = this.track(await this.rpc("settlement"));
    if (res.cvv_prompt) return { status: "cvv_required" };
    if (res.challenge && res.challenge !== "none") return { status: "challenge", kind: res.challenge as "3ds" | "captcha" | "login" };
    if (res.declined) return { status: "failed", reason: "payment declined on page" };
    if (res.settled && res.reference) return { status: "settled", reference: str(res.reference) };
    if (res.placed) return { status: "placed_unconfirmed" };
    return { status: "failed", reason: "no order confirmation detected" };
  }

  async close(): Promise<void> {
    try {
      await this.rpc("close");
    } catch {
      /* sidecar may already be gone */
    }
    this.rl?.close();
    this.proc?.kill();
  }
}

// --- helpers ---
function asArray(v: unknown): Array<Record<string, unknown>> {
  return Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Array<Record<string, unknown>>) : [];
}
function str(v: unknown): string {
  return typeof v === "string" ? v : typeof v === "number" ? String(v) : "";
}
function int(v: unknown): number {
  const n = typeof v === "number" ? v : Number.parseInt(str(v).replace(/[^0-9.-]/g, ""), 10);
  return Number.isFinite(n) ? Math.trunc(n) : 0;
}
/** The sidecar reports money in MAJOR units as displayed (e.g. 10.0 = $10); Fondaco uses minor units. */
function toMinor(v: unknown): number {
  const n = typeof v === "number" ? v : Number.parseFloat(str(v).replace(/[^0-9.]/g, ""));
  if (!Number.isFinite(n)) return 0;
  return Math.round(n * 100);
}
function hostOfSafe(url: string): string {
  try {
    return new URL(/^https?:\/\//i.test(url) ? url : `https://${url}`).hostname;
  } catch {
    return url;
  }
}
