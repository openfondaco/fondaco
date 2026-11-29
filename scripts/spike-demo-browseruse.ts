#!/usr/bin/env bun
// SAFE live demo of the `browseruse` engine (jev) behind Fondaco's BrowserDriver.
// Drives a guest-checkout merchant to the approval card via the Python
// browser-use sidecar, then STOPS — no payment, no card typed. Proves engine
// B end-to-end: the same CheckoutEngine + policy gate + guards, different engine.
//
// Requires the sidecar's Python env (browser-use installed). Point PYTHON at it.
import { CheckoutEngine } from "../src/checkout/checkout.ts";
import type { BrowserDriver } from "../src/driver/driver.ts";
import { BrowserUseDriver } from "../src/driver/browseruse-driver.ts";
import { parsePolicy } from "../src/policy/parse.ts";
import type { VaultPrefs } from "../src/vault/prefs.ts";

const TARGET_URL = "https://www.gymshark.com/products/gymshark-sports-bottle-with-straw-bottles-black-ss26";
const PYTHON = process.env.FONDACO_SIDECAR_PYTHON ?? `${import.meta.dir}/../pyspike/.venv/bin/python`;
const SCRIPT = `${import.meta.dir}/../sidecar/browseruse_sidecar.py`;

const policy = parsePolicy({
  version: "0.1",
  default: "deny",
  rules: [{ name: "gymshark", can: "buy", where: { merchant_domain: ["gymshark.com", "**.gymshark.com"], currency: "USD", amount: { lte: 5000 } } }]
});

// Fake prefs — we stop before payment; nothing is submitted.
const prefs: VaultPrefs = {
  shipping: { name: "Ada Lovelace", line1: "1 Analytical Way", city: "New York", state: "NY", postal_code: "10001", country: "United States" },
  contact: { email: "demo@example.com", phone: "2025550100" }
};

const openDrivers: BrowserDriver[] = [];

const engine = new CheckoutEngine({
  driverFactory: async (allowlist) => {
    const driver = new BrowserUseDriver({ allowlist, headless: false, pythonPath: PYTHON, scriptPath: SCRIPT, modelName: "gpt-5.4" });
    await driver.init();
    const realClose = driver.close.bind(driver);
    (driver as unknown as { close: () => Promise<void> }).close = async () => {};
    (driver as unknown as { realClose: () => Promise<void> }).realClose = realClose;
    openDrivers.push(driver);
    return driver;
  }
});

console.error(`[demo] engine=browseruse (jev). Driving ${TARGET_URL}`);
console.error("[demo] it will stop at the approval card — no payment, no card typed.\n");

const res = await engine.checkout({
  target: { kind: "product_url", url: TARGET_URL },
  constraints: { policy: [policy], prefs },
  idempotencyKey: "browseruse-demo-1"
});

console.error("\n[demo] === RESULT ===");
console.error(`[demo] browser is now on: ${openDrivers[0]?.currentUrl() ?? "(unknown)"}`);
console.error(`[demo] status: ${res.status} / next_action: ${(res as { next_action: string }).next_action}`);
if (res.status === "NEEDS_APPROVAL") {
  console.error(`[demo] APPROVAL CARD → ${res.approval.total} ${res.approval.currency} at ${res.approval.merchantDomain} (${res.approval.reason})`);
  console.error("[demo] ✅ reached the payment step via the browser-use engine, no PAN typed.");
} else if (res.status === "NEEDS_MANUAL") {
  console.error(`[demo] NEEDS_MANUAL (${res.reason}): ${res.detail}`);
} else if (res.status === "DENIED") {
  console.error(`[demo] DENIED: ${res.reason}`);
} else if (res.status === "FAILED") {
  console.error(`[demo] FAILED (${res.retryable ? "retryable" : "terminal"}): ${res.reason}`);
}

console.error("\n[demo] leaving the browser open for 5 minutes…");
await new Promise((r) => setTimeout(r, 300_000));
for (const d of openDrivers) await (d as unknown as { realClose: () => Promise<void> }).realClose();
console.error("[demo] closed.");
