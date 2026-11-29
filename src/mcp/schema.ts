// The JSON Schema for the single MCP tool, `checkout`. Hand-authored (not
// zod-generated) so every field carries a rich description + a concrete example
// — an agent should be able to call this correctly with no README (SC1). Policy
// and vault prefs are NOT tool inputs: they live in the user's local config, so
// an agent can never widen its own spending policy. The agent supplies only
// what it legitimately decides: what to buy, and an idempotency key.

export const CHECKOUT_TOOL_NAME = "checkout";

/** Server→client event emitted when a call returns NEEDS_APPROVAL. */
export const RESUME_EVENT = "notifications/fondaco/resume_after_approval";

export const CHECKOUT_TOOL_DESCRIPTION = [
  "Complete a purchase in a real browser on an arbitrary merchant, under the",
  "user's local spending policy, with a human authenticating the payment.",
  "",
  "Returns a discriminated union with an explicit `next_action`:",
  "- RECEIPT (next_action=done): settled. Stop.",
  "- NEEDS_APPROVAL (next_action=relay_and_wait): show the approval card to the",
  "  human, wait for them to authenticate, then call this tool again with the",
  "  returned `resumeToken`. NOT a retry — re-calling with the same",
  "  idempotencyKey replays the same pending state.",
  "- NEEDS_MANUAL (next_action=relay_and_wait): the merchant's stack can't be",
  "  driven automatically; a human must finish in the browser.",
  "- DENIED / FAILED (next_action=stop): terminal. Do not retry.",
  "- FAILED (next_action=retry): transient; a fresh call may succeed.",
  "- EXPIRED (next_action=restart): the handoff timed out; start over.",
  "",
  "Idempotent: a blind re-call with the same idempotencyKey never creates a",
  "second order. To authenticate a pending payment, call again with resumeToken."
].join("\n");

// --- target variants -----------------------------------------------------

const productQuery = {
  type: "object",
  description: "Search a merchant for a product and pick the matching result.",
  properties: {
    kind: { const: "product_query", description: "Discriminator." },
    startUrl: {
      type: "string",
      description: "Merchant page to open first (home or a search page). Must be on the policy allowlist.",
      examples: ["https://shop.example.com/"]
    },
    query: {
      type: "string",
      description: "Product search text. The driver matches on title (+ expectedPrice/expectedVariant if given); an ambiguous match pauses to the human.",
      examples: ["Blue Widget 500ml"]
    },
    expectedPrice: {
      type: "integer",
      description: "Optional. Expected unit price in MINOR units (e.g. cents) to disambiguate results.",
      examples: [2499]
    },
    expectedVariant: { type: "string", description: "Optional variant to disambiguate (size/color).", examples: ["Blue"] }
  },
  required: ["kind", "startUrl", "query"],
  additionalProperties: false
} as const;

const productUrl = {
  type: "object",
  description: "Open a known product URL directly.",
  properties: {
    kind: { const: "product_url", description: "Discriminator." },
    url: { type: "string", description: "The product page URL. Must be on the policy allowlist.", examples: ["https://shop.example.com/products/blue-widget"] }
  },
  required: ["kind", "url"],
  additionalProperties: false
} as const;

const cartUrl = {
  type: "object",
  description: "Open a pre-filled cart/checkout URL directly.",
  properties: {
    kind: { const: "cart_url", description: "Discriminator." },
    url: { type: "string", description: "The cart or checkout URL. Must be on the policy allowlist.", examples: ["https://shop.example.com/cart/abc123"] }
  },
  required: ["kind", "url"],
  additionalProperties: false
} as const;

export const CHECKOUT_INPUT_SCHEMA = {
  type: "object",
  description: "Either start a checkout ({target, idempotencyKey}) OR resume a pending one ({resumeToken, idempotencyKey}).",
  properties: {
    target: {
      description: "What to buy. One of: product_query, product_url, cart_url. Omit when resuming.",
      oneOf: [productQuery, productUrl, cartUrl]
    },
    idempotencyKey: {
      type: "string",
      description: "Caller-chosen stable key for this purchase intent. A re-call with the same key never creates a second order — it replays the prior result. Required.",
      examples: ["order-2026-11-29-abc123"]
    },
    resumeToken: {
      type: "string",
      description: "Present ONLY to resume after a NEEDS_APPROVAL handoff: the token from that result, once the human has authenticated. Omit when starting a fresh checkout.",
      examples: ["7b1c2d3e-4f56-7890-abcd-ef0123456789"]
    }
  },
  required: ["idempotencyKey"],
  additionalProperties: false,
  examples: [
    { idempotencyKey: "order-2026-11-29-abc123", target: { kind: "product_query", startUrl: "https://shop.example.com/", query: "Blue Widget 500ml", expectedPrice: 2499 } },
    { idempotencyKey: "order-2026-11-29-abc123", resumeToken: "7b1c2d3e-4f56-7890-abcd-ef0123456789" }
  ]
} as const;
