import { describe, expect, test } from "bun:test";
import { evaluatePolicy } from "./evaluate.ts";
import { parsePolicy, type ParsedPolicyDocument } from "./parse.ts";
import type { PurchaseIntent } from "./schemas.ts";

function intent(over: Partial<PurchaseIntent> = {}): PurchaseIntent {
  return {
    merchant: { domain: "shop.example.com" },
    offer: { id: "sku-1", title: "Thing", categories: ["gadget"] },
    amount: 2500,
    currency: "USD",
    ...over
  };
}

describe("parsePolicy (dependency-free validator)", () => {
  test("parses a minimal default-deny policy", () => {
    const doc = parsePolicy({ version: "0.1", default: "deny" });
    expect(doc.default).toBe("deny");
    expect(doc.rules).toEqual([]);
    expect(doc.limits).toEqual({});
  });

  test("parses rules, normalizing currency", () => {
    const doc = parsePolicy({
      version: "0.1",
      default: "deny",
      rules: [
        { name: "allow-shop", can: "buy", where: { merchant_domain: "*.example.com", currency: "usd", amount: { lte: 5000 } } }
      ]
    });
    expect(doc.rules[0]!.effect).toBe("can");
    expect(doc.rules[0]!.where!.currency).toBe("USD");
  });

  test("rejects unsupported version", () => {
    expect(() => parsePolicy({ version: "9", default: "deny" })).toThrow(/unsupported policy version/);
  });

  test("rejects a rule with both can and cannot", () => {
    expect(() => parsePolicy({ version: "0.1", default: "deny", rules: [{ name: "x", can: "buy", cannot: "buy" }] })).toThrow(
      /exactly one of can or cannot/
    );
  });

  test("rejects where.amount without where.currency", () => {
    expect(() =>
      parsePolicy({ version: "0.1", default: "deny", rules: [{ name: "x", can: "buy", where: { amount: { lte: 100 } } }] })
    ).toThrow(/where.amount requires where.currency/);
  });
});

describe("evaluatePolicy (default-deny)", () => {
  const allow = (over: object = {}): ParsedPolicyDocument =>
    parsePolicy({
      version: "0.1",
      default: "deny",
      rules: [{ name: "shop", can: "buy", where: { merchant_domain: "*.example.com", currency: "USD", amount: { lte: 5000 } } }],
      ...over
    });

  test("default-deny with no matching rule", async () => {
    const doc = parsePolicy({ version: "0.1", default: "deny" });
    expect(await evaluatePolicy([doc], intent())).toEqual({ status: "denied", reason: "default deny" });
  });

  test("allows when a can rule matches domain + amount", async () => {
    expect(await evaluatePolicy([allow()], intent())).toEqual({ status: "allowed", rule: "shop" });
  });

  test("denies a domain outside the allowlist glob", async () => {
    const res = await evaluatePolicy([allow()], intent({ merchant: { domain: "evil.test" } }));
    expect(res.status).toBe("denied");
  });

  test("denies when amount exceeds the cap", async () => {
    const res = await evaluatePolicy([allow()], intent({ amount: 99999 }));
    expect(res.status).toBe("denied");
  });

  test("cannot rule overrides a can rule", async () => {
    const doc = parsePolicy({
      version: "0.1",
      default: "deny",
      rules: [
        { name: "block-weapons", cannot: "buy", where: { offer_category: "weapon" } },
        { name: "shop", can: "buy", where: { merchant_domain: "*.example.com", currency: "USD", amount: { lte: 5000 } } }
      ]
    });
    const res = await evaluatePolicy([doc], intent({ offer: { id: "x", title: "knife", categories: ["weapon"] } }));
    expect(res).toEqual({ status: "denied", reason: "blocked by rule 'block-weapons'" });
  });

  test("approval_required above the per-rule threshold", async () => {
    const doc = parsePolicy({
      version: "0.1",
      default: "deny",
      rules: [
        {
          name: "shop",
          can: "buy",
          where: { merchant_domain: "*.example.com", currency: "USD", amount: { lte: 100000 } },
          requires_approval_above: { amount: 5000, currency: "USD" }
        }
      ]
    });
    const res = await evaluatePolicy([doc], intent({ amount: 6000 }));
    expect(res.status).toBe("approval_required");
  });

  test("limits without a vault are denied (spend_limits_require_vault)", async () => {
    const doc = parsePolicy({ version: "0.1", default: "allow", limits: { daily: { USD: 10000 } } });
    expect(await evaluatePolicy([doc], intent())).toEqual({ status: "denied", reason: "spend_limits_require_vault" });
  });

  test("limit windows enforced against the injected spend context", async () => {
    const doc = parsePolicy({ version: "0.1", default: "allow", limits: { daily: { USD: 10000 } } });
    const vault = { spendInWindow: async () => ({ pending: 8000, captured: 0 }) };
    const res = await evaluatePolicy([doc], intent({ amount: 5000 }), { vault });
    expect(res).toEqual({ status: "denied", reason: "daily_limit_exceeded" });
  });
});
