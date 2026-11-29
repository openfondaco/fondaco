// Fondaco — self-hosted, open-source (MIT) library + MCP server that lets an AI
// agent complete a checkout in a real browser, under a spending policy, with a
// human authenticating every payment. This is the library entry point; the MCP
// server lives at ./mcp (fondaco/mcp).

// The engine + the agent-first return contract.
export { CheckoutEngine, allowlistFromPolicy, type DriverFactory, type EngineOptions } from "./checkout/checkout.ts";
export type {
  ApprovalCard,
  CheckoutConstraints,
  CheckoutInput,
  CheckoutResult,
  CheckoutStatus,
  CheckoutTarget,
  NextAction,
  Receipt
} from "./checkout/contract.ts";
export { isTerminal, needsRelay } from "./checkout/contract.ts";
export { InMemoryIdempotencyStore, type IdempotencyStore } from "./checkout/idempotency.ts";
export { CheckoutSession, SessionRegistry, SessionExpiredError, type Clock } from "./checkout/session.ts";
export { interpretSettlement, isPaid, type SettlementOutcome } from "./checkout/settlement.ts";

// The Driver surface + the two model-proof guards.
export {
  BaseBrowserDriver,
  type BrowserDriver,
  type FieldDescriptor,
  type OrderSummary,
  type PaymentMethod,
  type ProductCandidate,
  type SettlementSignal
} from "./driver/driver.ts";
export { assertNavigationAllowed, hostOf, NavigationBlockedError } from "./driver/nav-guard.ts";
export { assertNotCardField, classifyCardField, PanFieldError } from "./driver/no-pan-guard.ts";
export { MockBrowserDriver } from "./driver/mock-driver.ts";

// Policy (vendored Steelyard default-deny engine).
export { evaluatePolicy, parsePolicy, domainMatches } from "./policy/index.ts";
export type { ParsedPolicyDocument, Decision, PurchaseIntent, Rule, SpendLimits, PolicySpendContext } from "./policy/index.ts";

// Vault (encrypted local store; no PAN).
export { VaultStore, type VaultStoreOptions } from "./vault/store.ts";
export { resolvePref, type VaultPrefs, type ShippingPrefs, type ContactPrefs, type CardRef } from "./vault/prefs.ts";

// Mock merchant fixtures (used by tests and the demo).
export * as mockMerchants from "./mock/merchant.ts";
