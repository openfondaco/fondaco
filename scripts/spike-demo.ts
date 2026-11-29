#!/usr/bin/env bun
// SAFE live-spike demo: launches Fondaco's REAL Stagehand driver (headful Chrome)
// and drives a guest-checkout merchant to the approval card — then STOPS. It
// never resumes, never submits payment, never types a card. The browser window
// stays open so you can watch it drive. No purchase is possible on this path.
import { CheckoutEngine } from "../src/checkout/checkout.ts";
import type { BrowserDriver } from "../src/driver/driver.ts";
import { StagehandDriver } from "../src/driver/stagehand-driver.ts";
import { parsePolicy } from "../src/policy/parse.ts";
import type { VaultPrefs } from "../src/vault/prefs.ts";

// Known guest-checkout target (no login wall), cheap item, $10.
const TARGET_URL = "https://www.gymshark.com/products/gymshark-sports-bottle-with-straw-bottles-black-ss26";

const policy = parsePolicy({
  version: "0.1",
  default: "deny",
  rules: [{ name: "gymshark", can: "buy", where: { merchant_domain: ["gymshark.com", "**.gymshark.com"], currency: "USD", amount: { lte: 5000 } } }]
});

// Fake prefs — we stop before payment, nothing is submitted.
const prefs: VaultPrefs = {
  shipping: { name: "Ada Lovelace", line1: "1 Analytical Way", city: "New York", state: "NY", postal_code: "10001", country: "United States" },
  contact: { email: "demo@example.com", phone: "2025550100" }
};

const openDrivers: BrowserDriver[] = [];

const engine = new CheckoutEngine({
  driverFactory: async (allowlist) => {
    // Stronger model → much better element grounding than the mini default.
    const driver = new StagehandDriver({ allowlist, headless: false, modelName: "openai/gpt-5.4" });
    await driver.init();
    // Neutralize close() during the demo so the window stays open even if a
    // mid-flow step fails — we close it ourselves after a viewing pause.
    const realClose = driver.close.bind(driver);
    (driver as unknown as { close: () => Promise<void> }).close = async () => {};
    (driver as unknown as { realClose: () => Promise<void> }).realClose = realClose;
    openDrivers.push(driver);
    return driver;
  }
});

console.error(`[demo] launching headful Chrome and driving ${TARGET_URL}`);
console.error("[demo] it will stop at the approval card — no payment, no card typed.\n");

const res = await engine.checkout({
  target: { kind: "product_url", url: TARGET_URL },
  constraints: { policy: [policy], prefs },
  idempotencyKey: "spike-demo-1"
});

console.error("\n[demo] === RESULT ===");
const finalUrl = openDrivers[0]?.currentUrl() ?? "(unknown)";
console.error(`[demo] browser is now on: ${finalUrl}`);
console.error(`[demo] status: ${res.status} / next_action: ${(res as { next_action: string }).next_action}`);
if (res.status === "NEEDS_APPROVAL") {
  console.error(`[demo] APPROVAL CARD → ${res.approval.total} ${res.approval.currency} at ${res.approval.merchantDomain} (reason: ${res.approval.reason})`);
  console.error("[demo] ✅ reached the payment step with a native wallet selected, no PAN typed. Stopping here.");
} else if (res.status === "NEEDS_MANUAL") {
  console.error(`[demo] NEEDS_MANUAL (${res.reason}): ${res.detail}`);
} else if (res.status === "DENIED") {
  console.error(`[demo] DENIED: ${res.reason}`);
} else if (res.status === "FAILED") {
  console.error(`[demo] FAILED (${res.retryable ? "retryable" : "terminal"}): ${res.reason}`);
}

console.error("\n[demo] leaving the browser open for 4 minutes so you can inspect it…");
await new Promise((r) => setTimeout(r, 240_000));
for (const d of openDrivers) await (d as unknown as { realClose: () => Promise<void> }).realClose();
console.error("[demo] closed.");
