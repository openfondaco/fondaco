// Vendored copy of Steelyard's buyer policy engine (default-deny), MIT.
// Publish-vs-dep is SPE-204 (post-v1); for v1 we vendor.
export { evaluatePolicy } from "./evaluate.ts";
export type { PolicySpendContext } from "./evaluate.ts";
export { domainMatches } from "./glob.ts";
export { normalizeCurrency, normalizeMerchantDomain } from "./normalize.ts";
export { parsePolicy } from "./parse.ts";
export type { ParsedPolicyDocument } from "./parse.ts";
export type { Decision, PurchaseIntent, Rule, SpendLimits } from "./schemas.ts";
