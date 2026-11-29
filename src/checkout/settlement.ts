// Settlement ≠ DOM "placed" (SPE-199 / SC6). After submitPayment() the page may
// SAY the order is placed, but a PSP fraud-hold can reverse silently, a CVV
// re-prompt can block a no-PAN flow, and an unconfirmed "placed" is not money
// moved. We report `paid` ONLY on an explicit settlement signal; every other
// signal is a non-success the agent must handle.
import type { SettlementSignal } from "../driver/driver.ts";

export type SettlementOutcome =
  | { kind: "settled"; reference: string }
  | { kind: "unconfirmed"; reason: string }
  | { kind: "cvv_required" }
  | { kind: "fraud_hold" }
  | { kind: "challenge"; challenge: "3ds" | "captcha" | "login" }
  | { kind: "failed"; reason: string };

/**
 * Collapse a raw settlement signal into a decision. The ONLY path to a paid
 * receipt is an explicit `settled` with a reference. `placed_unconfirmed` is
 * deliberately NOT success.
 */
export function interpretSettlement(signal: SettlementSignal): SettlementOutcome {
  switch (signal.status) {
    case "settled":
      return { kind: "settled", reference: signal.reference };
    case "placed_unconfirmed":
      return { kind: "unconfirmed", reason: "DOM reported 'order placed' but no settlement signal was confirmed" };
    case "cvv_required":
      return { kind: "cvv_required" };
    case "fraud_hold":
      return { kind: "fraud_hold" };
    case "challenge":
      return { kind: "challenge", challenge: signal.kind };
    case "failed":
      return { kind: "failed", reason: signal.reason };
  }
}

export function isPaid(outcome: SettlementOutcome): outcome is { kind: "settled"; reference: string } {
  return outcome.kind === "settled";
}
