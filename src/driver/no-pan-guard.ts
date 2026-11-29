// The safety spine (SPE-203 / SC4): Fondaco NEVER types or transmits a raw
// PAN or CVV. Every field-fill in every driver routes through this guard. If a
// code path ever tries to type into a card-number or CVV field, this throws —
// and a test asserts it does. We drive native saved-card / Apple Pay / Link
// buttons instead; a raw-PAN-only merchant yields needs_manual, never a typed PAN.

export class PanFieldError extends Error {
  readonly field: string;
  constructor(field: string, reason: string) {
    super(`no-PAN invariant: refusing to type into ${reason} field (${field})`);
    this.name = "PanFieldError";
    this.field = field;
  }
}

// Field identifiers that indicate a raw card-number input.
const PAN_PATTERNS: RegExp[] = [
  /\bcard[\s_-]*number\b/i,
  /\bcardnum/i,
  /\bpan\b/i,
  /\bccnum/i,
  /\bcc[\s_-]*number\b/i,
  /\bcredit[\s_-]*card\b/i,
  /\bnumero.*(carta|tarjeta|carte)\b/i,
  /\bautocomplete=?["']?cc-number/i
];

// Field identifiers that indicate a CVV / security code input.
const CVV_PATTERNS: RegExp[] = [
  /\bcvv\b/i,
  /\bcvc\b/i,
  /\bcv2\b/i,
  /\bcsc\b/i,
  /\bsecurity[\s_-]*code\b/i,
  /\bcard[\s_-]*code\b/i,
  /\bcvv2\b/i,
  /\bautocomplete=?["']?cc-csc/i
];

// Also block raw expiry if someone tries to feed card data through.
const CARD_EXP_PATTERNS: RegExp[] = [
  /\bcard[\s_-]*exp/i,
  /\bexp[\s_-]*(date|iry|month|year)\b/i,
  /\bautocomplete=?["']?cc-exp/i
];

/**
 * Classify a field descriptor (name/id/label/placeholder/selector/autocomplete
 * — concatenate whatever you have) as a protected card field, or null if safe.
 */
export function classifyCardField(descriptor: string): "pan" | "cvv" | "card-expiry" | null {
  if (PAN_PATTERNS.some((re) => re.test(descriptor))) return "pan";
  if (CVV_PATTERNS.some((re) => re.test(descriptor))) return "cvv";
  if (CARD_EXP_PATTERNS.some((re) => re.test(descriptor))) return "card-expiry";
  return null;
}

/**
 * Throw if the descriptor names a raw card/CVV field. Call this before ANY
 * driver types into a field.
 */
export function assertNotCardField(descriptor: string): void {
  const kind = classifyCardField(descriptor);
  if (kind) throw new PanFieldError(descriptor, kind);
}
