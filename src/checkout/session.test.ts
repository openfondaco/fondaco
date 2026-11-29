import { describe, expect, test } from "bun:test";
import { CheckoutSession, SessionExpiredError, SessionRegistry, type Clock } from "./session.ts";
import { interpretSettlement, isPaid } from "./settlement.ts";
import { isTerminal, needsRelay, type CheckoutResult } from "./contract.ts";
import type { BrowserDriver } from "../driver/driver.ts";

// A driver stub that only needs close() for the session machine tests.
function stubDriver(): BrowserDriver & { closed: boolean } {
  const d = { closed: false } as BrowserDriver & { closed: boolean };
  d.close = async () => {
    d.closed = true;
  };
  return d;
}

class MutableClock implements Clock {
  constructor(public t: number) {}
  now() {
    return this.t;
  }
}

const receipt = (key: string): CheckoutResult => ({
  status: "RECEIPT",
  next_action: "done",
  idempotencyKey: key,
  receipt: { merchantDomain: "shop.example.com", total: 1000, currency: "USD", lineItems: [], settlementReference: "ref_1" }
});

describe("CheckoutSession (SC5)", () => {
  test("awaitApproval → resume runs the continuation and returns its result", async () => {
    const session = new CheckoutSession(stubDriver(), { genToken: () => "tok-1" });
    const handoff = session.awaitApproval(60_000, async () => receipt("k1"));
    expect(handoff.resumeToken).toBe("tok-1");
    expect(session.state).toBe("awaiting_approval");

    const result = await session.resume();
    expect(result.status).toBe("RECEIPT");
    expect(session.state).toBe("resumed");
  });

  test("resume after expiry throws SessionExpiredError and closes", async () => {
    const clock = new MutableClock(1000);
    const session = new CheckoutSession(stubDriver(), { clock });
    session.awaitApproval(5_000, async () => receipt("k2"));
    expect(session.isExpired()).toBe(false);

    clock.t = 1000 + 5_000; // reach expiry
    expect(session.isExpired()).toBe(true);
    await expect(session.resume()).rejects.toBeInstanceOf(SessionExpiredError);
    expect(session.state).toBe("closed");
  });

  test("registry resolves a session by resumeToken", () => {
    const registry = new SessionRegistry();
    const session = new CheckoutSession(stubDriver(), { genToken: () => "tok-x" });
    session.awaitApproval(60_000, async () => receipt("k3"));
    registry.register(session);
    expect(registry.get("tok-x")).toBe(session);
    expect(registry.get("nope")).toBeUndefined();
  });

  test("cannot resume twice", async () => {
    const session = new CheckoutSession(stubDriver());
    session.awaitApproval(60_000, async () => receipt("k4"));
    await session.resume();
    await expect(session.resume()).rejects.toThrow(/cannot resume/);
  });
});

describe("contract helpers (SC2)", () => {
  test("NEEDS_APPROVAL is not retryable and relays", () => {
    const r: CheckoutResult = {
      status: "NEEDS_APPROVAL",
      next_action: "relay_and_wait",
      retryable: false,
      idempotencyKey: "k",
      resumeToken: "t",
      approval: { merchantDomain: "shop.example.com", total: 1000, currency: "USD", lineItems: [], reason: "3ds", expiresAt: 0 }
    };
    expect(r.retryable).toBe(false);
    expect(needsRelay(r)).toBe(true);
    expect(isTerminal(r)).toBe(false);
  });

  test("EXPIRED restarts and is retryable", () => {
    const r: CheckoutResult = { status: "EXPIRED", next_action: "restart", retryable: true, idempotencyKey: "k" };
    expect(r.next_action).toBe("restart");
    expect(r.retryable).toBe(true);
  });
});

describe("settlement interpretation (SC6)", () => {
  test("only a settled signal is paid", () => {
    const o = interpretSettlement({ status: "settled", reference: "pi_123" });
    expect(isPaid(o)).toBe(true);
  });

  test("DOM 'placed' without settlement is NOT paid", () => {
    const o = interpretSettlement({ status: "placed_unconfirmed" });
    expect(isPaid(o)).toBe(false);
    expect(o.kind).toBe("unconfirmed");
  });

  test("cvv_required and fraud_hold are non-success", () => {
    expect(isPaid(interpretSettlement({ status: "cvv_required" }))).toBe(false);
    expect(isPaid(interpretSettlement({ status: "fraud_hold" }))).toBe(false);
  });
});
