// The checkout orchestrator — the core mechanic. Runs the documented flow
// (GOAL.md "Checkout flow") against a BrowserDriver, so it works identically on
// the mock merchant (tests) and the live Stagehand driver (the spike). It wires
// the two policy choke points, the human handoff, and the settlement rule into
// the agent-first return contract.
import { evaluatePolicy } from "../policy/evaluate.ts";
import type { ParsedPolicyDocument } from "../policy/parse.ts";
import type { PurchaseIntent } from "../policy/schemas.ts";
import type { BrowserDriver, PaymentMethod } from "../driver/driver.ts";
import { NavigationBlockedError } from "../driver/nav-guard.ts";
import { PanFieldError } from "../driver/no-pan-guard.ts";
import { resolvePref } from "../vault/prefs.ts";
import {
  type ApprovalCard,
  type CheckoutInput,
  type CheckoutResult,
  type CheckoutTarget
} from "./contract.ts";
import { InMemoryIdempotencyStore, type IdempotencyStore } from "./idempotency.ts";
import { CheckoutSession, SessionExpiredError, SessionRegistry, systemClock, type Clock } from "./session.ts";
import { interpretSettlement } from "./settlement.ts";

/** Builds a driver for a checkout attempt. Mock in tests; Stagehand live. */
export type DriverFactory = (allowlist: string[], target: CheckoutTarget) => BrowserDriver | Promise<BrowserDriver>;

export interface EngineOptions {
  driverFactory: DriverFactory;
  idempotency?: IdempotencyStore;
  registry?: SessionRegistry;
  clock?: Clock;
}

const DEFAULT_APPROVAL_TTL_MS = 15 * 60 * 1000;
const NATIVE_KINDS = new Set<PaymentMethod["kind"]>([
  "saved-card",
  "apple-pay",
  "shop-pay",
  "google-pay",
  "link",
  "paypal"
]);

/**
 * Derive the navigation allowlist from the policy's `can` rules' merchant_domain
 * globs. This is what ties choke point #1 (nav) to the policy (SC3): the Driver
 * can only load domains the policy explicitly allows buying from.
 */
export function allowlistFromPolicy(documents: ParsedPolicyDocument[]): string[] {
  const globs = new Set<string>();
  for (const doc of documents) {
    for (const rule of doc.rules) {
      if (rule.effect !== "can" || !rule.where?.merchant_domain) continue;
      const patterns = Array.isArray(rule.where.merchant_domain) ? rule.where.merchant_domain : [rule.where.merchant_domain];
      for (const p of patterns) globs.add(p);
    }
  }
  return [...globs];
}

export class CheckoutEngine {
  private readonly driverFactory: DriverFactory;
  private readonly idempotency: IdempotencyStore;
  private readonly registry: SessionRegistry;
  private readonly clock: Clock;

  constructor(opts: EngineOptions) {
    this.driverFactory = opts.driverFactory;
    this.idempotency = opts.idempotency ?? new InMemoryIdempotencyStore();
    this.registry = opts.registry ?? new SessionRegistry();
    this.clock = opts.clock ?? systemClock;
  }

  async checkout(input: CheckoutInput): Promise<CheckoutResult> {
    const key = input.idempotencyKey;
    if (!key) {
      return { status: "FAILED", next_action: "stop", retryable: false, idempotencyKey: "", reason: "idempotencyKey is required" };
    }

    // Idempotency: a repeated key replays the stored result; the browser is
    // never driven twice, so a second order can never be created.
    const existing = this.idempotency.get(key);
    if (existing) return existing.result;

    const allowlist = allowlistFromPolicy(input.constraints.policy);
    const driver = await this.driverFactory(allowlist, input.target);
    const session = new CheckoutSession(driver, { clock: this.clock });
    session.idempotencyKey = key;

    let result: CheckoutResult;
    try {
      result = await this.drive(driver, session, input, key);
    } catch (err) {
      result = this.mapError(err, key);
    }

    this.idempotency.set(key, { result, sessionId: session.id });
    if (result.status === "NEEDS_APPROVAL") {
      this.registry.register(session); // keep browser alive for resume
    } else {
      await session.close();
    }
    return result;
  }

  async resumeAfterApproval(resumeToken: string): Promise<CheckoutResult> {
    const session = this.registry.get(resumeToken);
    if (!session) {
      return {
        status: "FAILED",
        next_action: "stop",
        retryable: false,
        idempotencyKey: "",
        reason: "unknown or already-consumed resume token"
      };
    }
    this.registry.delete(resumeToken); // single-use
    const key = session.idempotencyKey ?? "";

    let result: CheckoutResult;
    try {
      result = await session.resume();
    } catch (err) {
      if (err instanceof SessionExpiredError) {
        result = { status: "EXPIRED", next_action: "restart", retryable: true, idempotencyKey: key };
      } else {
        result = this.mapError(err, key);
      }
    }
    await session.close();
    this.idempotency.set(key, { result });
    return result;
  }

  // ---- the flow ----------------------------------------------------------

  private async drive(
    driver: BrowserDriver,
    session: CheckoutSession,
    input: CheckoutInput,
    key: string
  ): Promise<CheckoutResult> {
    const { target, constraints } = input;

    // Step 1: open.
    await driver.goto(startUrlOf(target));

    // Step 2: search + pick the right result.
    if (target.kind === "product_query") {
      await driver.search(target.query);
      const candidates = await driver.observeProducts();
      const matches = candidates.filter((c) => {
        if (!c.title.toLowerCase().includes(target.query.toLowerCase())) return false;
        if (target.expectedPrice !== undefined && c.price !== target.expectedPrice) return false;
        if (target.expectedVariant !== undefined && c.variant !== target.expectedVariant) return false;
        return true;
      });
      if (matches.length === 0) {
        return fail(key, "no product matched the query", false);
      }
      if (matches.length > 1) {
        // Ambiguous: a human must disambiguate, then the agent re-calls with a
        // tighter target. Modeled as NEEDS_MANUAL (relay_and_wait) rather than a
        // payment NEEDS_APPROVAL. (Assumption recorded in the PR.)
        return {
          status: "NEEDS_MANUAL",
          next_action: "relay_and_wait",
          retryable: false,
          idempotencyKey: key,
          reason: "ambiguous_product",
          detail: `${matches.length} products matched "${target.query}": ${matches.map((m) => `${m.title} (${m.variant ?? "-"}, ${m.price})`).join("; ")}`
        };
      }
      await driver.addToCart(matches[0]!.ref);
    } else {
      // product_url / cart_url: the first observable product is the target.
      const candidates = await driver.observeProducts();
      if (candidates[0]) await driver.addToCart(candidates[0].ref);
    }

    // Step 3: go to checkout.
    await driver.gotoCheckout();

    // Step 4: fill forms from vault prefs — never invent data.
    for (const field of await driver.requiredFields()) {
      if (!field.required) continue;
      if (!field.prefKey) {
        return manual(key, "missing_field", `required field '${field.name}' has no vault pref mapping`);
      }
      const value = resolvePref(constraints.prefs, field.prefKey);
      if (value === undefined || value === "") {
        return manual(key, "missing_field", `no vault pref for required field '${field.name}' (${field.prefKey})`);
      }
      await driver.fillField(field, value);
    }

    // Step 5: select payment — prefer native; NEVER a raw-PAN form.
    const methods = await driver.listPaymentMethods();
    const native = methods.find((m) => NATIVE_KINDS.has(m.kind));
    if (!native) {
      const onlyRaw = methods.some((m) => m.kind === "raw-pan-form");
      return manual(
        key,
        "unsupported_stack",
        onlyRaw
          ? "merchant offers only a raw card-number form; no-PAN invariant cannot type it"
          : "no native saved-card / Apple Pay / Link payment method found"
      );
    }
    await driver.selectPaymentMethod(native.ref);

    // Step 6: extract total + line items → PurchaseIntent.
    const summary = await driver.extractOrderSummary();
    const intent: PurchaseIntent = {
      merchant: { domain: summary.merchantDomain },
      offer: { id: target.kind === "product_query" ? target.query : summary.merchantDomain, title: summary.lineItems[0]?.title ?? "order", categories: [] },
      amount: summary.total,
      currency: summary.currency
    };

    // Step 7: pre-payment gate.
    const decision = await evaluatePolicy(constraints.policy, intent, { vault: constraints.spendContext });
    if (decision.status === "denied") {
      return { status: "DENIED", next_action: "stop", retryable: false, idempotencyKey: key, reason: decision.reason };
    }

    // Human authenticates every payment: always pause here (invariant), whether
    // policy said allowed or approval_required.
    const approval: ApprovalCard = {
      merchantDomain: summary.merchantDomain,
      total: summary.total,
      currency: summary.currency,
      lineItems: summary.lineItems,
      reason: decision.status === "approval_required" ? "policy_approval_required" : "payment_authentication",
      expiresAt: 0 // filled in by awaitApproval below
    };
    const ttl = constraints.approvalTtlMs ?? DEFAULT_APPROVAL_TTL_MS;
    const handoff = session.awaitApproval(ttl, () => this.settle(driver, key, summary));
    approval.expiresAt = handoff.expiresAt;

    return {
      status: "NEEDS_APPROVAL",
      next_action: "relay_and_wait",
      retryable: false,
      idempotencyKey: key,
      resumeToken: handoff.resumeToken,
      approval
    };
  }

  // Step 8: resume → submit → confirm settlement. Only a confirmed settlement
  // signal yields a paid RECEIPT.
  private async settle(
    driver: BrowserDriver,
    key: string,
    summary: Awaited<ReturnType<BrowserDriver["extractOrderSummary"]>>
  ): Promise<CheckoutResult> {
    await driver.submitPayment();
    const outcome = interpretSettlement(await driver.settlementSignal());
    switch (outcome.kind) {
      case "settled":
        return {
          status: "RECEIPT",
          next_action: "done",
          idempotencyKey: key,
          receipt: {
            merchantDomain: summary.merchantDomain,
            total: summary.total,
            currency: summary.currency,
            lineItems: summary.lineItems,
            settlementReference: outcome.reference
          }
        };
      case "cvv_required":
        return manual(key, "cvv_required", "merchant re-prompted for CVV; cannot proceed without typing card data");
      case "challenge":
        return manual(key, `challenge_${outcome.challenge}`, "a browser challenge appeared after submit; human must complete it in the browser");
      case "unconfirmed":
        return fail(key, outcome.reason, true);
      case "fraud_hold":
        return fail(key, "payment held / reversed by the PSP fraud check; not settled", false);
      case "failed":
        return fail(key, outcome.reason, false);
    }
  }

  private mapError(err: unknown, key: string): CheckoutResult {
    if (err instanceof NavigationBlockedError) {
      return { status: "DENIED", next_action: "stop", retryable: false, idempotencyKey: key, reason: err.message };
    }
    if (err instanceof PanFieldError) {
      return manual(key, "pan_field_blocked", err.message);
    }
    return fail(key, err instanceof Error ? err.message : String(err), false);
  }
}

function startUrlOf(target: CheckoutTarget): string {
  switch (target.kind) {
    case "product_query":
      return target.startUrl;
    case "product_url":
      return target.url;
    case "cart_url":
      return target.url;
  }
}

function fail(key: string, reason: string, retryable: boolean): CheckoutResult {
  return { status: "FAILED", next_action: retryable ? "retry" : "stop", retryable, idempotencyKey: key, reason };
}

function manual(key: string, reason: string, detail: string): CheckoutResult {
  return { status: "NEEDS_MANUAL", next_action: "relay_and_wait", retryable: false, idempotencyKey: key, reason, detail };
}
