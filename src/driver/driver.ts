// The Driver surface the checkout flow runs against. The MOCK driver (tests)
// and the Stagehand driver (live) both implement it by subclassing
// BaseBrowserDriver, which makes the two model-proof choke points structural:
// goto() always runs the nav allowlist guard, fillField() always runs the
// no-PAN guard. A subclass cannot skip them — it only implements the _do* hooks.
import { assertNavigationAllowed } from "./nav-guard.ts";
import { assertNotCardField } from "./no-pan-guard.ts";

export interface FieldDescriptor {
  /** form field name / id — primary classification signal */
  name: string;
  label?: string;
  selector?: string;
  autocomplete?: string;
  placeholder?: string;
  required?: boolean;
  /** which vault pref supplies this field's value (e.g. "shipping.line1") */
  prefKey?: string;
}

export interface ProductCandidate {
  /** opaque handle the driver understands (selector, index, product id…) */
  ref: string;
  title: string;
  /** minor units (cents) */
  price: number;
  currency: string;
  variant?: string;
  url?: string;
}

export interface OrderLineItem {
  title: string;
  qty: number;
  /** minor units, line total */
  amount: number;
}

export interface OrderSummary {
  merchantDomain: string;
  lineItems: OrderLineItem[];
  /** minor units, grand total including tax + shipping */
  total: number;
  currency: string;
}

export type PaymentMethodKind =
  | "saved-card" // native saved card (no typing)
  | "apple-pay"
  | "shop-pay"
  | "google-pay"
  | "link"
  | "paypal"
  | "raw-pan-form" // only a blank card-number form — UNSUPPORTED (no-PAN)
  | "other";

export interface PaymentMethod {
  ref: string;
  kind: PaymentMethodKind;
  label: string;
}

/**
 * What the post-submit page actually tells us. "placed" in the DOM is NOT
 * settlement — only `settled` reports a confirmed payment.
 */
export type SettlementSignal =
  | { status: "settled"; reference: string }
  | { status: "placed_unconfirmed" }
  | { status: "cvv_required" }
  | { status: "fraud_hold" }
  | { status: "challenge"; kind: "3ds" | "captcha" | "login" }
  | { status: "failed"; reason: string };

export interface BrowserDriver {
  readonly allowlist: string[];
  goto(url: string): Promise<void>;
  currentUrl(): string;
  search(query: string): Promise<void>;
  observeProducts(): Promise<ProductCandidate[]>;
  addToCart(ref: string): Promise<void>;
  gotoCheckout(): Promise<void>;
  requiredFields(): Promise<FieldDescriptor[]>;
  fillField(field: FieldDescriptor, value: string): Promise<void>;
  listPaymentMethods(): Promise<PaymentMethod[]>;
  selectPaymentMethod(ref: string): Promise<void>;
  extractOrderSummary(): Promise<OrderSummary>;
  submitPayment(): Promise<void>;
  settlementSignal(): Promise<SettlementSignal>;
  close(): Promise<void>;
}

export abstract class BaseBrowserDriver implements BrowserDriver {
  readonly allowlist: string[];
  protected url = "";

  constructor(allowlist: string[]) {
    this.allowlist = [...allowlist];
  }

  async goto(url: string): Promise<void> {
    // Choke point #1: in code, before anything loads.
    assertNavigationAllowed(url, this.allowlist);
    this.url = url;
    await this._doGoto(url);
  }

  currentUrl(): string {
    return this.url;
  }

  async fillField(field: FieldDescriptor, value: string): Promise<void> {
    // Choke point: the safety spine. Concatenate every signal we have so a
    // card/CVV field is caught no matter which attribute reveals it.
    const descriptor = [field.name, field.label, field.selector, field.autocomplete, field.placeholder, field.prefKey]
      .filter(Boolean)
      .join(" ");
    assertNotCardField(descriptor);
    await this._doFillField(field, value);
  }

  // Subclass hooks — never see unguarded navigation or card fields.
  protected abstract _doGoto(url: string): Promise<void>;
  protected abstract _doFillField(field: FieldDescriptor, value: string): Promise<void>;

  abstract search(query: string): Promise<void>;
  abstract observeProducts(): Promise<ProductCandidate[]>;
  abstract addToCart(ref: string): Promise<void>;
  abstract gotoCheckout(): Promise<void>;
  abstract requiredFields(): Promise<FieldDescriptor[]>;
  abstract listPaymentMethods(): Promise<PaymentMethod[]>;
  abstract selectPaymentMethod(ref: string): Promise<void>;
  abstract extractOrderSummary(): Promise<OrderSummary>;
  abstract submitPayment(): Promise<void>;
  abstract settlementSignal(): Promise<SettlementSignal>;
  abstract close(): Promise<void>;
}
