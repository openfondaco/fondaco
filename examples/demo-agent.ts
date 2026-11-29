#!/usr/bin/env bun
// SC7 demo: an "agent" completes a purchase end-to-end on the MOCK merchant —
// no real card, no network. This is the same path a real agent takes over MCP,
// minus the transport. Run it: `bun run examples/demo-agent.ts`
import { CheckoutEngine } from "../src/checkout/checkout.ts";
import { MockBrowserDriver } from "../src/driver/mock-driver.ts";
import { happyPathMerchant } from "../src/mock/merchant.ts";
import { parsePolicy } from "../src/policy/parse.ts";
import type { VaultPrefs } from "../src/vault/prefs.ts";

const prefs: VaultPrefs = {
  shipping: { name: "Ada Lovelace", line1: "1 Analytical Way", city: "London", postal_code: "EC1A 1AA", country: "GB" },
  contact: { email: "ada@example.com" }
};

const policy = parsePolicy({
  version: "0.1",
  default: "deny",
  rules: [{ name: "mock-shop", can: "buy", where: { merchant_domain: "mock.shop.test", currency: "USD", amount: { lte: 10000 } } }]
});

const engine = new CheckoutEngine({
  driverFactory: (allowlist) => new MockBrowserDriver(happyPathMerchant(), allowlist)
});

// 1) Agent asks to buy something.
const first = await engine.checkout({
  target: { kind: "product_query", startUrl: "https://mock.shop.test/", query: "Blue Widget" },
  constraints: { policy: [policy], prefs },
  idempotencyKey: "demo-order-1"
});
console.log("1) checkout →", first.status, "/", first.next_action);

if (first.status !== "NEEDS_APPROVAL") {
  console.log("   (did not reach the approval handoff)", first);
  process.exit(1);
}

// 2) The human sees the approval card and authenticates (simulated here).
console.log(`   approval card: ${first.approval.total} ${first.approval.currency} at ${first.approval.merchantDomain}`);
console.log("   [human taps to authenticate the payment…]");

// 3) Agent resumes with the token.
const done = await engine.resumeAfterApproval(first.resumeToken);
console.log("2) resume_after_approval →", done.status, "/", done.next_action);
if (done.status === "RECEIPT") {
  console.log(`   RECEIPT: settlement reference ${done.receipt.settlementReference}`);
}

// 4) A blind re-call with the same key never creates a second order.
const replay = await engine.checkout({
  target: { kind: "product_query", startUrl: "https://mock.shop.test/", query: "Blue Widget" },
  constraints: { policy: [policy], prefs },
  idempotencyKey: "demo-order-1"
});
console.log("3) blind re-call (same idempotencyKey) →", replay.status, "(no second order)");
