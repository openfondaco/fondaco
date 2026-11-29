import { describe, expect, test } from "bun:test";
import { assertNavigationAllowed, hostOf, NavigationBlockedError } from "./nav-guard.ts";
import { assertNotCardField, classifyCardField, PanFieldError } from "./no-pan-guard.ts";

describe("nav allowlist guard (SC3a)", () => {
  test("default-deny: empty allowlist blocks everything", () => {
    expect(() => assertNavigationAllowed("https://shop.example.com", [])).toThrow(NavigationBlockedError);
  });

  test("allows a host matching an allowlist glob", () => {
    expect(assertNavigationAllowed("https://checkout.example.com/cart", ["*.example.com"])).toBe("checkout.example.com");
  });

  test("blocks a host off the allowlist", () => {
    expect(() => assertNavigationAllowed("https://evil.test/pay", ["*.example.com"])).toThrow(/not on the policy/);
  });

  test("blocks a redirect to a sibling domain not covered by the glob", () => {
    expect(() => assertNavigationAllowed("https://tracker.ads.net", ["shop.example.com"])).toThrow(NavigationBlockedError);
  });

  test("refuses non-http(s) schemes (data:, javascript:, file:)", () => {
    expect(() => assertNavigationAllowed("javascript:alert(1)", ["*"])).toThrow(/non-http/);
    expect(() => assertNavigationAllowed("file:///etc/passwd", ["*"])).toThrow(/non-http/);
  });

  test("hostOf defaults a scheme-less value to https", () => {
    expect(hostOf("shop.example.com/path")).toBe("shop.example.com");
  });
});

describe("no-PAN guard (SC4)", () => {
  test("classifies card-number fields", () => {
    expect(classifyCardField("cardNumber")).toBe("pan");
    expect(classifyCardField("cc-number")).toBe("pan");
    expect(classifyCardField("autocomplete=cc-number")).toBe("pan");
    expect(classifyCardField("Credit Card")).toBe("pan");
  });

  test("classifies CVV / security-code fields", () => {
    expect(classifyCardField("cvv")).toBe("cvv");
    expect(classifyCardField("cvc")).toBe("cvv");
    expect(classifyCardField("Security Code")).toBe("cvv");
    expect(classifyCardField("autocomplete=cc-csc")).toBe("cvv");
  });

  test("leaves non-card fields alone", () => {
    expect(classifyCardField("email")).toBeNull();
    expect(classifyCardField("shipping address line1")).toBeNull();
    expect(classifyCardField("postal_code")).toBeNull();
  });

  test("assertNotCardField throws on a PAN field", () => {
    expect(() => assertNotCardField("cardNumber")).toThrow(PanFieldError);
  });

  test("assertNotCardField throws on a CVV field", () => {
    expect(() => assertNotCardField("security code cvv")).toThrow(/no-PAN invariant/);
  });

  test("assertNotCardField is a no-op for a normal field", () => {
    expect(() => assertNotCardField("email")).not.toThrow();
  });
});
