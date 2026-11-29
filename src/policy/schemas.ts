// Vendored from Steelyard SDK (packages/core/src/schemas.ts), MIT.
// Trimmed to the subset Fondaco's policy guard needs. Kept dependency-free
// (no zod) so the core + tests run with zero install — per CONTEXT.md.

export interface SpendLimits {
  daily?: Record<string, number>;
  weekly?: Record<string, number>;
  monthly?: Record<string, number>;
}

export interface Rule {
  name: string;
  effect: "can" | "cannot";
  action: "buy";
  where?: {
    merchant_domain?: string | string[];
    currency?: string | string[];
    amount?: {
      lte?: number;
      gte?: number;
      between?: [number, number];
    };
    offer_category?: string | string[];
  };
  requires_approval_above?: {
    amount: number;
    currency: string;
  };
}

export type Decision =
  | { status: "allowed"; rule: string }
  | { status: "denied"; reason: string }
  | {
      status: "approval_required";
      threshold: { amount: number; currency: string };
      matched_rule: string;
    };

/**
 * A normalized intent to purchase, built by the Driver from the extracted order
 * summary (step 6 of the checkout flow) and fed to `evaluatePolicy` at the
 * pre-payment gate (step 7). `offer.categories` is model-asserted → advisory
 * only; the safety boundary is `merchant.domain` + `amount` + human-sees-card.
 */
export interface PurchaseIntent {
  merchant: {
    /** The domain the browser is actually on — the real safety signal. */
    domain: string;
    /** What the agent/merchant claimed, if different. Advisory. */
    declared_domain?: string;
  };
  offer: { id: string; title: string; categories: string[] };
  /** Minor units (e.g. cents). Integer. */
  amount: number;
  currency: string;
  intent_id?: string;
}
