import { describe, expect, test } from "bun:test";
import { CheckoutEngine, allowlistFromPolicy, type DriverFactory } from "./checkout.ts";
import { MockBrowserDriver } from "../driver/mock-driver.ts";
import {
  fraudHoldMerchant,
  happyPathMerchant,
  missingFieldMerchant,
  unconfirmedMerchant,
  unsupportedStackMerchant,
  type MockMerchantConfig
} from "../mock/merchant.ts";
import { parsePolicy } from "../policy/parse.ts";
import type { CheckoutInput } from "./contract.ts";
import type { VaultPrefs } from "../vault/prefs.ts";
import { type Clock } from "./session.ts";

const prefs: VaultPrefs = {
  shipping: { name: "Ada Lovelace", line1: "1 Analytical Way", city: "London", postal_code: "EC1A 1AA", country: "GB" },
  contact: { email: "ada@example.com" },
  card: { id: "pm_saved_visa", brand: "visa", last4: "4242" }
};

const policy = parsePolicy({
  version: "0.1",
  default: "deny",
  rules: [
    { name: "mock-shop", can: "buy", where: { merchant_domain: "mock.shop.test", currency: "USD", amount: { lte: 10000 } } }
  ]
});

function engineFor(config: MockMerchantConfig, clock?: Clock) {
  const drivers: MockBrowserDriver[] = [];
  const driverFactory: DriverFactory = (allowlist) => {
    const d = new MockBrowserDriver(config, allowlist);
    drivers.push(d);
    return d;
  };
  const engine = new CheckoutEngine(clock ? { driverFactory, clock } : { driverFactory });
  return { engine, drivers };
}

function input(over: Partial<CheckoutInput> = {}): CheckoutInput {
  return {
    target: { kind: "product_query", startUrl: "https://mock.shop.test/", query: "Blue Widget" },
    constraints: { policy: [policy], prefs },
    idempotencyKey: "key-1",
    ...over
  };
}

describe("allowlistFromPolicy (SC3)", () => {
  test("derives nav allowlist from can-rule merchant_domain globs", () => {
    expect(allowlistFromPolicy([policy])).toEqual(["mock.shop.test"]);
  });
});

describe("end-to-end on the mock merchant (SC7)", () => {
  test("happy path: drive → gate → NEEDS_APPROVAL → resume → RECEIPT", async () => {
    const { engine, drivers } = engineFor(happyPathMerchant());
    const first = await engine.checkout(input());
    expect(first.status).toBe("NEEDS_APPROVAL");
    if (first.status !== "NEEDS_APPROVAL") throw new Error("unreachable");

    expect(first.approval.merchantDomain).toBe("mock.shop.test");
    expect(first.approval.total).toBe(2499 + 500);
    // no card/CVV field was ever filled (SC4 at the flow level)
    expect(drivers[0]!.filled.every((f) => f.field.name !== "cardNumber")).toBe(true);
    expect(drivers[0]!.selectedPaymentRef).toBe("pm_saved_visa");

    const done = await engine.resumeAfterApproval(first.resumeToken);
    expect(done.status).toBe("RECEIPT");
    if (done.status !== "RECEIPT") throw new Error("unreachable");
    expect(done.receipt.settlementReference).toBe("mock_pi_ok");
    expect(done.next_action).toBe("done");
    expect(drivers[0]!.closed).toBe(true);
  });

  test("unsupported stack (raw-PAN only) → NEEDS_MANUAL, no PAN typed", async () => {
    const { engine } = engineFor(unsupportedStackMerchant());
    const res = await engine.checkout(input());
    expect(res.status).toBe("NEEDS_MANUAL");
    if (res.status !== "NEEDS_MANUAL") throw new Error("unreachable");
    expect(res.reason).toBe("unsupported_stack");
    expect(res.next_action).toBe("relay_and_wait");
  });

  test("missing required field with no pref → NEEDS_MANUAL", async () => {
    const { engine } = engineFor(missingFieldMerchant());
    const res = await engine.checkout(input());
    expect(res.status).toBe("NEEDS_MANUAL");
    if (res.status !== "NEEDS_MANUAL") throw new Error("unreachable");
    expect(res.reason).toBe("missing_field");
  });
});

describe("settlement is not DOM 'placed' (SC6)", () => {
  test("placed_unconfirmed → FAILED (retryable), not RECEIPT", async () => {
    const { engine } = engineFor(unconfirmedMerchant());
    const first = await engine.checkout(input());
    if (first.status !== "NEEDS_APPROVAL") throw new Error("expected approval");
    const res = await engine.resumeAfterApproval(first.resumeToken);
    expect(res.status).toBe("FAILED");
    if (res.status !== "FAILED") throw new Error("unreachable");
    expect(res.retryable).toBe(true);
  });

  test("fraud_hold → FAILED (non-retryable), not RECEIPT", async () => {
    const { engine } = engineFor(fraudHoldMerchant());
    const first = await engine.checkout(input());
    if (first.status !== "NEEDS_APPROVAL") throw new Error("expected approval");
    const res = await engine.resumeAfterApproval(first.resumeToken);
    expect(res.status).toBe("FAILED");
    if (res.status !== "FAILED") throw new Error("unreachable");
    expect(res.retryable).toBe(false);
  });
});

describe("policy guard hard-stop (SC3b)", () => {
  test("amount over cap → DENIED", async () => {
    const expensive = { ...happyPathMerchant(), extraCharges: 20000 };
    const { engine } = engineFor(expensive);
    const res = await engine.checkout(input());
    expect(res.status).toBe("DENIED");
    expect(res.next_action).toBe("stop");
  });

  test("navigation off the allowlist → DENIED", async () => {
    const offAllowlist = { ...happyPathMerchant(), domain: "evil.test", startUrl: "https://evil.test/" };
    const { engine } = engineFor(offAllowlist);
    const res = await engine.checkout(
      input({ target: { kind: "product_query", startUrl: "https://evil.test/", query: "Blue Widget" } })
    );
    expect(res.status).toBe("DENIED");
  });
});

describe("idempotency + resume contract (SC2)", () => {
  test("blind re-call with same key replays the result (no second order)", async () => {
    const { engine, drivers } = engineFor(happyPathMerchant());
    const a = await engine.checkout(input());
    const b = await engine.checkout(input());
    expect(b).toEqual(a); // same resumeToken, same approval — not a new attempt
    expect(drivers.length).toBe(1); // the browser was driven exactly once
  });

  test("NEEDS_APPROVAL is not retryable; resuming advances it", async () => {
    const { engine } = engineFor(happyPathMerchant());
    const first = await engine.checkout(input());
    if (first.status !== "NEEDS_APPROVAL") throw new Error("expected approval");
    expect(first.retryable).toBe(false);
    const done = await engine.resumeAfterApproval(first.resumeToken);
    expect(done.status).toBe("RECEIPT");
    // after terminal, the stored result replays as RECEIPT
    const replay = await engine.checkout(input());
    expect(replay.status).toBe("RECEIPT");
  });

  test("expired approval → EXPIRED → restart", async () => {
    let t = 1_000_000;
    const clock: Clock = { now: () => t };
    const { engine } = engineFor(happyPathMerchant(), clock);
    const first = await engine.checkout(input({ constraints: { policy: [policy], prefs, approvalTtlMs: 5000 } }));
    if (first.status !== "NEEDS_APPROVAL") throw new Error("expected approval");
    t += 6000; // past TTL
    const res = await engine.resumeAfterApproval(first.resumeToken);
    expect(res.status).toBe("EXPIRED");
    if (res.status !== "EXPIRED") throw new Error("unreachable");
    expect(res.next_action).toBe("restart");
    expect(res.retryable).toBe(true);
  });
});
