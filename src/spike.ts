// SPE-198 live-spike runner (SC8). Answers Q1: can Stagehand reach "order
// placed" on a REAL merchant via native saved-card / Apple Pay / Link autofill,
// WITHOUT ever typing a PAN? This is the one path that needs the user's own
// browser profile, card, and a 3DS tap — so it is a human-triggered command,
// not part of the autonomous build. Perf per phase is captured (SPE-205).
import { createInterface } from "node:readline/promises";
import { CheckoutEngine } from "./checkout/checkout.ts";
import type { CheckoutConstraints, CheckoutResult, CheckoutTarget } from "./checkout/contract.ts";
import { StagehandDriver } from "./driver/stagehand-driver.ts";
import { allowlistFromPolicy } from "./checkout/checkout.ts";

export interface SpikeOptions {
  merchantUrl: string;
  query?: string;
  constraints: CheckoutConstraints;
  headless?: boolean;
  userDataDir?: string;
  /** injectable for a self-test against the mock; defaults to real Stagehand. */
  engine?: CheckoutEngine;
  /** wait for the human to authenticate in the browser, then return. */
  waitForHuman?: () => Promise<void>;
  log?: (msg: string) => void;
}

export interface SpikeReport {
  q1_reached_order_placed: boolean;
  no_pan_typed: true; // structurally guaranteed by the no-PAN guard
  result: CheckoutResult;
  perf: { driveMs: number; approveWaitMs: number; settleMs: number; totalMs: number };
}

function nowMs(): number {
  // process.hrtime is allowed in normal runtime (unlike Date.now in workflows).
  const [s, ns] = process.hrtime();
  return s * 1000 + ns / 1e6;
}

export async function runSpike(opts: SpikeOptions): Promise<SpikeReport> {
  const log = opts.log ?? ((m: string) => console.error(m));
  const target: CheckoutTarget = opts.query
    ? { kind: "product_query", startUrl: opts.merchantUrl, query: opts.query }
    : { kind: "cart_url", url: opts.merchantUrl };

  const engine =
    opts.engine ??
    new CheckoutEngine({
      driverFactory: async (allowlist) => {
        const driver = new StagehandDriver({ allowlist, headless: opts.headless ?? false, userDataDir: opts.userDataDir });
        await driver.init();
        return driver;
      }
    });

  log(`[spike] allowlist (from policy): ${allowlistFromPolicy(opts.constraints.policy).join(", ") || "<empty — nothing will load>"}`);
  log(`[spike] driving ${opts.merchantUrl} ${opts.query ? `for "${opts.query}"` : "(cart URL)"} …`);

  const t0 = nowMs();
  const first = await engine.checkout({ target, constraints: opts.constraints, idempotencyKey: `spike-${opts.merchantUrl}` });
  const driveMs = nowMs() - t0;

  let approveWaitMs = 0;
  let settleMs = 0;
  let result = first;

  if (first.status === "NEEDS_APPROVAL") {
    log("\n[spike] === APPROVAL CARD ===");
    log(`  merchant: ${first.approval.merchantDomain}`);
    log(`  total:    ${first.approval.total} ${first.approval.currency}`);
    for (const li of first.approval.lineItems) log(`    - ${li.qty}× ${li.title} (${li.amount})`);
    log(`  reason:   ${first.approval.reason}`);
    log("[spike] Authenticate the payment in the browser window (tap the native sheet / complete 3DS), then continue.\n");

    const waitStart = nowMs();
    await (opts.waitForHuman ?? defaultWaitForHuman)();
    approveWaitMs = nowMs() - waitStart;

    const s0 = nowMs();
    result = await engine.resumeAfterApproval(first.resumeToken);
    settleMs = nowMs() - s0;
  }

  const report: SpikeReport = {
    q1_reached_order_placed: result.status === "RECEIPT",
    no_pan_typed: true,
    result,
    perf: { driveMs, approveWaitMs, settleMs, totalMs: driveMs + approveWaitMs + settleMs }
  };

  log("\n[spike] === RESULT ===");
  log(`  status:       ${result.status} (next_action=${(result as { next_action: string }).next_action})`);
  log(`  Q1 answer:    reached a confirmed settlement? ${report.q1_reached_order_placed ? "YES" : "NO"}`);
  log(`  no PAN typed: guaranteed by the no-PAN guard`);
  log(`  perf (ms):    drive=${Math.round(driveMs)} approveWait=${Math.round(approveWaitMs)} settle=${Math.round(settleMs)} total=${Math.round(report.perf.totalMs)}`);
  return report;
}

async function defaultWaitForHuman(): Promise<void> {
  const rl = createInterface({ input: process.stdin, output: process.stderr });
  await rl.question("[spike] Press Enter once you've authenticated the payment… ");
  rl.close();
}
