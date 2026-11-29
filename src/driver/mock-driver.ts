// The MOCK driver. Drives the in-memory fake merchant so the whole checkout
// flow is exercised in tests with no browser, no network, no real card. It
// subclasses BaseBrowserDriver, so it inherits the nav allowlist + no-PAN
// guards for free — the same structural guarantees the live Stagehand driver
// will get. It records what it did so tests can assert (e.g. "no card field was
// ever filled").
import {
  BaseBrowserDriver,
  type FieldDescriptor,
  type OrderSummary,
  type PaymentMethod,
  type ProductCandidate,
  type SettlementSignal
} from "./driver.ts";
import type { MockMerchantConfig } from "../mock/merchant.ts";

export class MockBrowserDriver extends BaseBrowserDriver {
  readonly config: MockMerchantConfig;
  readonly filled: Array<{ field: FieldDescriptor; value: string }> = [];
  pickedProductRef?: string;
  selectedPaymentRef?: string;
  submitted = false;
  closed = false;

  constructor(config: MockMerchantConfig, allowlist: string[]) {
    super(allowlist);
    this.config = config;
  }

  protected async _doGoto(_url: string): Promise<void> {
    // no-op: the mock has no real page to load.
  }

  protected async _doFillField(field: FieldDescriptor, value: string): Promise<void> {
    this.filled.push({ field, value });
  }

  async search(_query: string): Promise<void> {
    // mock catalog is already "loaded"; nothing to do.
  }

  async observeProducts(): Promise<ProductCandidate[]> {
    return this.config.products.map(({ url, ...rest }) => ({ ...rest, url }));
  }

  async addToCart(ref: string): Promise<void> {
    this.pickedProductRef = ref;
  }

  async gotoCheckout(): Promise<void> {
    await this.goto(`https://${this.config.domain}/checkout`);
  }

  async requiredFields(): Promise<FieldDescriptor[]> {
    return this.config.requiredFields;
  }

  async listPaymentMethods(): Promise<PaymentMethod[]> {
    return this.config.paymentMethods;
  }

  async selectPaymentMethod(ref: string): Promise<void> {
    this.selectedPaymentRef = ref;
  }

  async extractOrderSummary(): Promise<OrderSummary> {
    const picked = this.config.products.find((p) => p.ref === this.pickedProductRef) ?? this.config.products[0]!;
    const lineItems = this.config.lineItems ?? [{ title: picked.title, qty: 1, amount: picked.price }];
    const subtotal = lineItems.reduce((sum, li) => sum + li.amount, 0);
    return {
      merchantDomain: this.config.domain,
      lineItems,
      total: subtotal + (this.config.extraCharges ?? 0),
      currency: picked.currency
    };
  }

  async submitPayment(): Promise<void> {
    this.submitted = true;
  }

  async settlementSignal(): Promise<SettlementSignal> {
    if (!this.submitted) return { status: "failed", reason: "settlement queried before payment submitted" };
    return this.config.settlement;
  }

  async close(): Promise<void> {
    this.closed = true;
  }
}
