// The agent-first return contract (SPE-200 / SC2). Every checkout() call returns
// a discriminated union carrying an explicit `next_action`, so a calling agent
// never has to guess what to do next or re-read a README. A blind re-call with
// the same idempotencyKey never produces a second order (see idempotency.ts).
import type { OrderSummary } from "../driver/driver.ts";

/**
 * What the agent should do with this result. This is the whole point of the
 * contract: unambiguous, non-overlapping instructions.
 * - done:           terminal success. Stop.
 * - relay_and_wait: show the human the approval card / manual reason, then call
 *                   resume_after_approval(resumeToken). NOT a retry — re-calling
 *                   checkout() will not advance it.
 * - stop:           terminal failure (policy denied / non-retryable). Do not retry.
 * - retry:          transient failure; a fresh checkout() call may succeed.
 * - restart:        the session expired; start a new checkout from scratch.
 */
export type NextAction = "done" | "relay_and_wait" | "stop" | "retry" | "restart";

/** The one human-facing surface, shared by 3DS / CAPTCHA / login / "ask above $X". */
export interface ApprovalCard {
  merchantDomain: string;
  total: number;
  currency: string;
  lineItems: OrderSummary["lineItems"];
  /**
   * why the human is being asked. "payment_authentication" is the baseline —
   * the invariant that a human authenticates EVERY payment (tap / 3DS / OTP);
   * the others are specific triggers that surfaced this card.
   */
  reason: "payment_authentication" | "policy_approval_required" | "3ds" | "captcha" | "login";
  /** epoch ms after which the resumeToken is dead and the agent must restart. */
  expiresAt: number;
}

export interface Receipt {
  merchantDomain: string;
  total: number;
  currency: string;
  lineItems: OrderSummary["lineItems"];
  /** confirmed settlement reference — NOT a DOM "order placed" string. */
  settlementReference: string;
}

export type CheckoutResult =
  // Settled. Terminal success.
  | { status: "RECEIPT"; next_action: "done"; idempotencyKey: string; receipt: Receipt }
  // Needs a human to approve / authenticate (policy threshold or 3DS/CAPTCHA/login).
  | {
      status: "NEEDS_APPROVAL";
      next_action: "relay_and_wait";
      retryable: false;
      idempotencyKey: string;
      resumeToken: string;
      approval: ApprovalCard;
    }
  // The merchant's stack can't be driven no-PAN (only a raw-PAN form, or a missing
  // required field with no vault pref). A human must finish in the browser.
  | {
      status: "NEEDS_MANUAL";
      next_action: "relay_and_wait";
      retryable: false;
      idempotencyKey: string;
      reason: string;
      detail: string;
    }
  // Policy hard-stop. Terminal.
  | { status: "DENIED"; next_action: "stop"; retryable: false; idempotencyKey: string; reason: string }
  // Something failed. retryable distinguishes stop vs retry.
  | { status: "FAILED"; next_action: "stop" | "retry"; retryable: boolean; idempotencyKey: string; reason: string }
  // The resumeToken expired before the human acted. Start over.
  | { status: "EXPIRED"; next_action: "restart"; retryable: true; idempotencyKey: string };

export type CheckoutStatus = CheckoutResult["status"];

/** True when a result is terminal (no resume / retry will advance this exact call). */
export function isTerminal(result: CheckoutResult): boolean {
  return result.status === "RECEIPT" || result.status === "DENIED" || result.next_action === "stop";
}

/** True when the agent should hand off to a human and then resume. */
export function needsRelay(result: CheckoutResult): boolean {
  return result.next_action === "relay_and_wait";
}

// ---- Public checkout() input --------------------------------------------

export type CheckoutTarget =
  | { kind: "product_query"; startUrl: string; query: string; expectedPrice?: number; expectedVariant?: string }
  | { kind: "product_url"; url: string }
  | { kind: "cart_url"; url: string };

export interface CheckoutConstraints {
  /** Policy documents (project doc first, then global). Default-deny. */
  policy: import("../policy/parse.ts").ParsedPolicyDocument[];
  /** Shipping + contact prefs. Never invented; a missing required field pauses. */
  prefs: import("../vault/prefs.ts").VaultPrefs;
  /** How long an approval handoff stays resumable, ms. Default 15 min. */
  approvalTtlMs?: number;
  /** Optional ledger context for spend-limit windows. */
  spendContext?: import("../policy/evaluate.ts").PolicySpendContext;
}

export interface CheckoutInput {
  target: CheckoutTarget;
  constraints: CheckoutConstraints;
  /** Blind re-call with the same key never double-charges. Required. */
  idempotencyKey: string;
}
