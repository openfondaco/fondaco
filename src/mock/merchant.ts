// A local, in-memory fake merchant — the SPE-198 mock fixture. It stands in for
// a real checkout page so the ENTIRE flow (drive → policy-gate → handoff →
// settlement) is proven with no real card and no network. The live run of the
// same flow on a real merchant is the human-gated spike (scripts/spike.ts).
import type { FieldDescriptor, OrderLineItem, PaymentMethod, ProductCandidate, SettlementSignal } from "../driver/driver.ts";

export interface MockProduct extends ProductCandidate {
  url: string;
}

/** The scripted behaviour the mock exposes to the driver. */
export interface MockMerchantConfig {
  domain: string;
  startUrl: string;
  products: MockProduct[];
  /** shipping/contact fields the form requires (each carries a prefKey). */
  requiredFields: FieldDescriptor[];
  /** native methods offered. Include only a raw-pan-form to model an unsupported stack. */
  paymentMethods: PaymentMethod[];
  /** line items the checkout extracts (defaults to the picked product as qty 1). */
  lineItems?: OrderLineItem[];
  /** shipping + tax added on top of line items, minor units. */
  extraCharges?: number;
  /** what submitPayment ultimately settles to (after the human handoff). */
  settlement: SettlementSignal;
}

const DEFAULT_FIELDS: FieldDescriptor[] = [
  { name: "email", prefKey: "contact.email", required: true },
  { name: "fullName", prefKey: "shipping.name", required: true },
  { name: "address1", prefKey: "shipping.line1", required: true },
  { name: "city", prefKey: "shipping.city", required: true },
  { name: "postalCode", prefKey: "shipping.postal_code", required: true },
  { name: "country", prefKey: "shipping.country", required: true }
];

const SAVED_CARD: PaymentMethod = { ref: "pm_saved_visa", kind: "saved-card", label: "Visa ending 4242 (saved)" };

const WIDGET: MockProduct = {
  ref: "sku-widget",
  title: "Blue Widget",
  price: 2499,
  currency: "USD",
  variant: "Blue",
  url: "https://mock.shop.test/products/blue-widget"
};

/** Happy path: native saved card, clean settlement. */
export function happyPathMerchant(): MockMerchantConfig {
  return {
    domain: "mock.shop.test",
    startUrl: "https://mock.shop.test/",
    products: [WIDGET, { ...WIDGET, ref: "sku-widget-red", title: "Red Widget", variant: "Red", price: 2499 }],
    requiredFields: DEFAULT_FIELDS,
    paymentMethods: [SAVED_CARD, { ref: "pm_link", kind: "link", label: "Link" }],
    extraCharges: 500,
    settlement: { status: "settled", reference: "mock_pi_ok" }
  };
}

/** The merchant only offers a blank card-number form — no-PAN cannot proceed. */
export function unsupportedStackMerchant(): MockMerchantConfig {
  return {
    ...happyPathMerchant(),
    paymentMethods: [{ ref: "pm_raw", kind: "raw-pan-form", label: "Enter card details" }],
    settlement: { status: "failed", reason: "unreachable: raw-PAN only" }
  };
}

/** DOM says "order placed" but no settlement signal ever confirms. */
export function unconfirmedMerchant(): MockMerchantConfig {
  return { ...happyPathMerchant(), settlement: { status: "placed_unconfirmed" } };
}

/** PSP fraud-hold reverses the charge silently after "placed". */
export function fraudHoldMerchant(): MockMerchantConfig {
  return { ...happyPathMerchant(), settlement: { status: "fraud_hold" } };
}

/** A required field with no matching vault pref → must pause to the human. */
export function missingFieldMerchant(): MockMerchantConfig {
  return {
    ...happyPathMerchant(),
    requiredFields: [...DEFAULT_FIELDS, { name: "taxId", prefKey: "shipping.taxId", required: true }]
  };
}
