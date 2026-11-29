// Idempotency (SPE-200 / SC2). A checkout() call records its result under the
// caller's idempotencyKey. A repeated call with the same key returns the stored
// result verbatim — it never drives the browser a second time, so it can never
// produce a second order. Pending (NEEDS_APPROVAL/NEEDS_MANUAL) states are
// replayed with the SAME resumeToken, so a retrying agent resumes rather than
// restarts.
import type { CheckoutResult } from "./contract.ts";

export interface IdempotencyRecord {
  result: CheckoutResult;
  /** session that owns the live browser, if the call is mid-handoff. */
  sessionId?: string;
}

export interface IdempotencyStore {
  get(key: string): IdempotencyRecord | undefined;
  set(key: string, record: IdempotencyRecord): void;
  delete(key: string): void;
}

/** Process-local store. Sufficient for v1 (one host, one process). */
export class InMemoryIdempotencyStore implements IdempotencyStore {
  private readonly map = new Map<string, IdempotencyRecord>();

  get(key: string): IdempotencyRecord | undefined {
    return this.map.get(key);
  }

  set(key: string, record: IdempotencyRecord): void {
    this.map.set(key, record);
  }

  delete(key: string): void {
    this.map.delete(key);
  }
}
