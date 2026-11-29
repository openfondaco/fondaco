import { describe, expect, test } from "bun:test";
import { BrowserUseDriver } from "./browseruse-driver.ts";
import { NavigationBlockedError } from "./nav-guard.ts";
import { PanFieldError } from "./no-pan-guard.ts";

// A fake sidecar: canned responses per method, so we test the TS mapping +
// guards with no Python and no browser.
function fakeDriver(over: Record<string, Record<string, unknown>> = {}) {
  const calls: Array<{ method: string; params: Record<string, unknown> }> = [];
  const responses: Record<string, Record<string, unknown>> = {
    start: { ok: true },
    goto: { current_url: "https://mock.shop.test/" },
    act: { current_url: "https://mock.shop.test/checkout", note: "ok" },
    observe_products: {
      current_url: "https://mock.shop.test/",
      products: [{ title: "Blue Widget", price: 24.99, currency: "USD", variant: "Blue", url: "https://mock.shop.test/p/1" }]
    },
    required_fields: { current_url: "https://mock.shop.test/checkout", fields: [{ name: "email", label: "Email", pref_key: "contact.email", required: true }] },
    payment_methods: { current_url: "x", methods: [{ kind: "shop-pay", label: "Shop Pay" }, { kind: "raw-pan-form", label: "Card" }] },
    order_summary: { current_url: "https://mock.shop.test/checkout", merchant_domain: "mock.shop.test", currency: "USD", total: 29.99, line_items: [{ title: "Blue Widget", qty: 1, amount: 24.99 }] },
    settlement: { current_url: "x", settled: true, reference: "pi_123" },
    fill_field: { current_url: "x" },
    close: { ok: true },
    ...over
  };
  const rpcHandler = async (method: string, params: Record<string, unknown>) => {
    calls.push({ method, params });
    return responses[method] ?? {};
  };
  const driver = new BrowserUseDriver({ allowlist: ["mock.shop.test"], rpcHandler });
  return { driver, calls };
}

describe("BrowserUseDriver (mock sidecar)", () => {
  test("guards: goto off the allowlist throws before any RPC", async () => {
    const { driver, calls } = fakeDriver();
    await driver.init();
    await expect(driver.goto("https://evil.test/")).rejects.toBeInstanceOf(NavigationBlockedError);
    expect(calls.some((c) => c.method === "goto")).toBe(false); // never reached the sidecar
  });

  test("guards: filling a card field throws before any RPC", async () => {
    const { driver, calls } = fakeDriver();
    await driver.init();
    await expect(driver.fillField({ name: "cardNumber" }, "4111111111111111")).rejects.toBeInstanceOf(PanFieldError);
    expect(calls.some((c) => c.method === "fill_field")).toBe(false);
  });

  test("observeProducts converts major→minor units", async () => {
    const { driver } = fakeDriver();
    await driver.init();
    const products = await driver.observeProducts();
    expect(products[0]!.price).toBe(2499); // 24.99 → minor units
    expect(products[0]!.ref).toBe("https://mock.shop.test/p/1");
  });

  test("extractOrderSummary converts totals to minor units", async () => {
    const { driver } = fakeDriver();
    await driver.init();
    const s = await driver.extractOrderSummary();
    expect(s.total).toBe(2999);
    expect(s.lineItems[0]!.amount).toBe(2499);
  });

  test("Shop Pay is surfaced as a native method kind", async () => {
    const { driver } = fakeDriver();
    await driver.init();
    const methods = await driver.listPaymentMethods();
    expect(methods.map((m) => m.kind)).toEqual(["shop-pay", "raw-pan-form"]);
  });

  test("settlement maps a settled signal", async () => {
    const { driver } = fakeDriver();
    await driver.init();
    expect(await driver.settlementSignal()).toEqual({ status: "settled", reference: "pi_123" });
  });

  test("currentUrl tracks the sidecar's reported url", async () => {
    const { driver } = fakeDriver();
    await driver.init();
    await driver.goto("https://mock.shop.test/");
    await driver.gotoCheckout();
    expect(driver.currentUrl()).toBe("https://mock.shop.test/checkout");
  });
});
