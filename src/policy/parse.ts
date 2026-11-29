// Dependency-free policy validator. Replaces Steelyard's zod+yaml schema.ts so
// the core + tests run with zero install (CONTEXT.md). Accepts a plain JS object
// (from JSON, or a lazily-imported YAML parse at the CLI edge) and validates it
// into a ParsedPolicyDocument. Same shape + rule semantics as the Steelyard
// original (version "0.1", default-deny, can/cannot rules, where/limits).
import type { Rule, SpendLimits } from "./schemas.ts";
import { normalizeCurrency } from "./normalize.ts";

export interface ParsedPolicyDocument {
  path: string;
  default: "deny" | "allow";
  rules: Rule[];
  limits: SpendLimits;
}

class PolicyError extends Error {}

export function parsePolicy(raw: unknown, path = "<policy>"): ParsedPolicyDocument {
  const fail = (msg: string): never => {
    throw new PolicyError(`${path}: ${msg}`);
  };
  if (!isRecord(raw)) return fail("policy must be a mapping");

  if (raw.version !== "0.1") return fail("unsupported policy version (expected \"0.1\")");
  if (raw.default !== "deny" && raw.default !== "allow") {
    return fail("default must be \"deny\" or \"allow\"");
  }

  const rawRules = raw.rules === undefined ? [] : raw.rules;
  if (!Array.isArray(rawRules)) return fail("rules must be a list");
  const rules = rawRules.map((rule, i) => parseRule(rule, `${path}:rules/${i}`, fail));

  const limits = parseLimits(raw.limits, path, fail);

  return { path, default: raw.default, rules, limits };
}

function parseRule(raw: unknown, where: string, fail: (m: string) => never): Rule {
  if (!isRecord(raw)) return fail(`${where}: rule must be a mapping`);
  if (typeof raw.name !== "string" || raw.name.length === 0) {
    return fail(`${where}: rule.name is required`);
  }
  const hasCan = raw.can !== undefined;
  const hasCannot = raw.cannot !== undefined;
  if (hasCan === hasCannot) return fail(`${where}: exactly one of can or cannot is required`);
  if (hasCan && raw.can !== "buy") return fail(`${where}: can must be "buy"`);
  if (hasCannot && raw.cannot !== "buy") return fail(`${where}: cannot must be "buy"`);

  const rule: Rule = {
    name: raw.name,
    effect: hasCannot ? "cannot" : "can",
    action: "buy"
  };

  if (raw.where !== undefined) rule.where = parseWhere(raw.where, where, fail);
  if (raw.requires_approval_above !== undefined) {
    const t = raw.requires_approval_above;
    if (!isRecord(t) || !isNonNegInt(t.amount) || typeof t.currency !== "string") {
      return fail(`${where}: requires_approval_above needs { amount, currency }`);
    }
    rule.requires_approval_above = { amount: t.amount, currency: normalizeCurrency(t.currency) };
  }
  return rule;
}

function parseWhere(raw: unknown, where: string, fail: (m: string) => never): Rule["where"] {
  if (!isRecord(raw)) return fail(`${where}: where must be a mapping`);
  const out: NonNullable<Rule["where"]> = {};
  if (raw.merchant_domain !== undefined) out.merchant_domain = asStringOrStringArray(raw.merchant_domain, `${where}.merchant_domain`, fail);
  if (raw.offer_category !== undefined) out.offer_category = asStringOrStringArray(raw.offer_category, `${where}.offer_category`, fail);
  if (raw.currency !== undefined) {
    const cur = asStringOrStringArray(raw.currency, `${where}.currency`, fail);
    out.currency = Array.isArray(cur) ? cur.map(normalizeCurrency) : normalizeCurrency(cur);
  }
  if (raw.amount !== undefined) {
    if (raw.currency === undefined) return fail(`${where}: where.amount requires where.currency`);
    out.amount = parseAmount(raw.amount, `${where}.amount`, fail);
  }
  return out;
}

function parseAmount(raw: unknown, where: string, fail: (m: string) => never): NonNullable<Rule["where"]>["amount"] {
  if (!isRecord(raw)) return fail(`${where} must be a mapping`);
  const out: NonNullable<NonNullable<Rule["where"]>["amount"]> = {};
  if (raw.lte !== undefined) {
    if (!isNonNegInt(raw.lte)) return fail(`${where}.lte must be a non-negative integer`);
    out.lte = raw.lte;
  }
  if (raw.gte !== undefined) {
    if (!isNonNegInt(raw.gte)) return fail(`${where}.gte must be a non-negative integer`);
    out.gte = raw.gte;
  }
  if (raw.between !== undefined) {
    if (!Array.isArray(raw.between) || raw.between.length !== 2 || !isNonNegInt(raw.between[0]) || !isNonNegInt(raw.between[1])) {
      return fail(`${where}.between must be [int, int]`);
    }
    out.between = [raw.between[0], raw.between[1]];
  }
  return out;
}

function parseLimits(raw: unknown, path: string, fail: (m: string) => never): SpendLimits {
  if (raw === undefined) return {};
  if (!isRecord(raw)) return fail("limits must be a mapping");
  const out: SpendLimits = {};
  for (const window of ["daily", "weekly", "monthly"] as const) {
    const values = raw[window];
    if (values === undefined) continue;
    if (!isRecord(values)) return fail(`limits.${window} must be a mapping of currency → amount`);
    const entry: Record<string, number> = {};
    for (const [currency, amount] of Object.entries(values)) {
      if (!isNonNegInt(amount)) return fail(`limits.${window}.${currency} must be a non-negative integer`);
      entry[normalizeCurrency(currency)] = amount;
    }
    out[window] = entry;
  }
  return out;
}

function asStringOrStringArray(value: unknown, where: string, fail: (m: string) => never): string | string[] {
  if (typeof value === "string") return value;
  if (Array.isArray(value) && value.every((v) => typeof v === "string")) return value as string[];
  return fail(`${where} must be a string or list of strings`);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonNegInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}
