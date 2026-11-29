// The session machine (SPE-202 / SC5). A CheckoutSession owns the live browser,
// the resumeToken, and the expiry across the human handoff. The flow pauses at
// NEEDS_APPROVAL, stashes the post-approval continuation, and hands the agent a
// resumeToken. resume_after_approval(token) runs the continuation — unless the
// session expired first, in which case the caller gets EXPIRED → restart.
import { randomUUID } from "node:crypto";
import type { BrowserDriver } from "../driver/driver.ts";
import type { CheckoutResult } from "./contract.ts";

export type SessionState = "running" | "awaiting_approval" | "resumed" | "closed";

/** Injectable clock so expiry is deterministic in tests. */
export interface Clock {
  now(): number;
}
export const systemClock: Clock = { now: () => Date.now() };

const DEFAULT_APPROVAL_TTL_MS = 15 * 60 * 1000;

export class CheckoutSession {
  readonly id: string;
  readonly driver: BrowserDriver;
  state: SessionState = "running";
  resumeToken?: string;
  expiresAt?: number;
  /** the caller's idempotencyKey, so resume/expiry can update the right record. */
  idempotencyKey?: string;

  private readonly clock: Clock;
  private readonly genToken: () => string;
  private continuation?: () => Promise<CheckoutResult>;

  constructor(driver: BrowserDriver, opts: { id?: string; clock?: Clock; genToken?: () => string } = {}) {
    this.driver = driver;
    this.id = opts.id ?? randomUUID();
    this.clock = opts.clock ?? systemClock;
    this.genToken = opts.genToken ?? (() => randomUUID());
  }

  /**
   * Transition into the human handoff. Stores the continuation to run on
   * resume and returns the resumeToken + absolute expiry the agent should relay.
   */
  awaitApproval(ttlMs: number, continuation: () => Promise<CheckoutResult>): { resumeToken: string; expiresAt: number } {
    if (this.state !== "running") {
      throw new Error(`cannot awaitApproval from state '${this.state}'`);
    }
    this.resumeToken = this.genToken();
    this.expiresAt = this.clock.now() + (ttlMs > 0 ? ttlMs : DEFAULT_APPROVAL_TTL_MS);
    this.continuation = continuation;
    this.state = "awaiting_approval";
    return { resumeToken: this.resumeToken, expiresAt: this.expiresAt };
  }

  isExpired(): boolean {
    return this.expiresAt !== undefined && this.clock.now() >= this.expiresAt;
  }

  /**
   * Run the stashed continuation. Throws SessionExpiredError if the TTL lapsed,
   * so the orchestrator can map it to an EXPIRED result and close the browser.
   */
  async resume(): Promise<CheckoutResult> {
    if (this.state !== "awaiting_approval") {
      throw new Error(`cannot resume from state '${this.state}'`);
    }
    if (this.isExpired()) {
      this.state = "closed";
      throw new SessionExpiredError(this.id);
    }
    this.state = "resumed";
    const continuation = this.continuation!;
    return continuation();
  }

  async close(): Promise<void> {
    if (this.state === "closed") return;
    this.state = "closed";
    this.continuation = undefined;
    await this.driver.close();
  }
}

export class SessionExpiredError extends Error {
  readonly sessionId: string;
  constructor(sessionId: string) {
    super(`checkout session ${sessionId} expired before approval`);
    this.name = "SessionExpiredError";
    this.sessionId = sessionId;
  }
}

/** Maps resumeToken → session for resume_after_approval lookups. */
export class SessionRegistry {
  private readonly byToken = new Map<string, CheckoutSession>();

  register(session: CheckoutSession): void {
    if (!session.resumeToken) throw new Error("session has no resumeToken to register");
    this.byToken.set(session.resumeToken, session);
  }

  get(resumeToken: string): CheckoutSession | undefined {
    return this.byToken.get(resumeToken);
  }

  delete(resumeToken: string): void {
    this.byToken.delete(resumeToken);
  }
}
