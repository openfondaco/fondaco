import { describe, expect, test } from "bun:test";
import { runSpike } from "./spike.ts";
import { CheckoutEngine, type DriverFactory } from "./checkout/checkout.ts";
import { MockBrowserDriver } from "./driver/mock-driver.ts";
import { happyPathMerchant } from "./mock/merchant.ts";
import { parsePolicy } from "./policy/parse.ts";
import type { VaultPrefs } from "./vault/prefs.ts";

const prefs: VaultPrefs = {
  shipping: { name: "Ada", line1: "1 Way", city: "London", postal_code: "EC1A 1AA", country: "GB" },
  contact: { email: "ada@example.com" }
};
const policy = parsePolicy({
  version: "0.1",
  default: "deny",
  rules: [{ name: "mock", can: "buy", where: { merchant_domain: "mock.shop.test", currency: "USD", amount: { lte: 10000 } } }]
});

describe("spike runner self-test on the mock (SC8 harness)", () => {
  test("drives to approval, waits for the (simulated) human, resumes to RECEIPT", async () => {
    const driverFactory: DriverFactory = (allowlist) => new MockBrowserDriver(happyPathMerchant(), allowlist);
    const engine = new CheckoutEngine({ driverFactory });
    const logs: string[] = [];

    const report = await runSpike({
      merchantUrl: "https://mock.shop.test/",
      query: "Blue Widget",
      constraints: { policy: [policy], prefs },
      engine,
      waitForHuman: async () => {}, // simulate the human authenticating instantly
      log: (m) => logs.push(m)
    });

    expect(report.q1_reached_order_placed).toBe(true);
    expect(report.no_pan_typed).toBe(true);
    expect(report.result.status).toBe("RECEIPT");
    expect(report.perf.totalMs).toBeGreaterThanOrEqual(0);
    expect(logs.some((l) => l.includes("APPROVAL CARD"))).toBe(true);
  });
});
