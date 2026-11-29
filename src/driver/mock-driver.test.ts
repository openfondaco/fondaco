import { describe, expect, test } from "bun:test";
import { MockBrowserDriver } from "./mock-driver.ts";
import { happyPathMerchant } from "../mock/merchant.ts";
import { PanFieldError } from "./no-pan-guard.ts";
import { NavigationBlockedError } from "./nav-guard.ts";

describe("driver-level invariants", () => {
  test("SC4: fillField refuses a card-number field via the inherited guard", async () => {
    const d = new MockBrowserDriver(happyPathMerchant(), ["mock.shop.test"]);
    await expect(d.fillField({ name: "cardNumber" }, "4111111111111111")).rejects.toBeInstanceOf(PanFieldError);
    await expect(d.fillField({ name: "cvv" }, "123")).rejects.toBeInstanceOf(PanFieldError);
    // and nothing was recorded as filled
    expect(d.filled.length).toBe(0);
  });

  test("SC4: a card field disguised in autocomplete is still refused", async () => {
    const d = new MockBrowserDriver(happyPathMerchant(), ["mock.shop.test"]);
    await expect(d.fillField({ name: "x", autocomplete: "cc-number" }, "4111")).rejects.toBeInstanceOf(PanFieldError);
  });

  test("SC4: a normal field fills fine", async () => {
    const d = new MockBrowserDriver(happyPathMerchant(), ["mock.shop.test"]);
    await d.fillField({ name: "email", prefKey: "contact.email" }, "ada@example.com");
    expect(d.filled[0]!.value).toBe("ada@example.com");
  });

  test("SC3a: goto off the allowlist is blocked by the inherited guard", async () => {
    const d = new MockBrowserDriver(happyPathMerchant(), ["mock.shop.test"]);
    await expect(d.goto("https://evil.test/")).rejects.toBeInstanceOf(NavigationBlockedError);
  });
});
