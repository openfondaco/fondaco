# CONTEXT — Fondaco (handoff for a fresh session)

This file carries the full background so a new Claude session can pick up without
re-deriving anything. Read this, then `GOAL.md` (what to build + success criteria).
Depth lives in the design doc and Linear (links at the bottom).

---

## TL;DR
Fondaco is an **open-source (MIT), self-hosted** TypeScript **library + agent-facing
MCP server**. An AI agent calls `checkout(target, constraints)`; Fondaco drives a
**real browser** (Stagehand v3) to complete a purchase on an arbitrary merchant,
under a **spending policy**, with a **human authenticating each payment**. It is NOT
a business, NOT a payment service/SaaS — the user runs it on their own machine with
their own card. It was spun out of the Steelyard SDK (reuses its buyer policy engine
and browser-manual mode).

## How we got here (so you don't re-open settled questions)
Fondaco came out of a /office-hours session on Steelyard, then went through
/plan-eng-review, an outside-voice cold read, /plan-ceo-review, and
/plan-devex-review. The important turns:
- Started as "take Steelyard's buying half + browser automation, let agents check out."
- Market research: in-agent retail checkout converts ~3x worse than buy-on-site, and
  both the merchant-feed side (Shopify/Stripe/Agorio) and the hosted wallet side
  (OpenAI/Coinbase) have incumbents. The open lane is **self-hosted, protocol/engine-
  neutral, own-your-stack**.
- The outside-voice cold read raised hard truths: Apple Pay is infeasible for
  automation (device/biometric attestation); CVV re-prompts can break "no-PAN";
  `NEEDS_MANUAL` may be the modal outcome; "order placed" in the DOM ≠ settled
  payment (PSP fraud-holds reverse silently); SCA is a legal wall.
- **CEO review decision:** the owner chose to KEEP autonomous no-PAN checkout as v1
  (against the reviewer's cart-handoff recommendation), with explicit kill criteria.
- **DX review:** primary user is the AI agent calling the tool → the return contract
  must be idempotent and unambiguous or agents double-buy / misread pending states.

## Decisions + the WHY (do NOT re-litigate)
1. **Autonomous no-PAN checkout is v1** (not cart-handoff). Owner conviction. Kill
   criteria: the spike's coverage number. If native autofill works on too few
   merchants, or CVV/SCA/PSP-reversal make `NEEDS_MANUAL` the modal outcome, revisit
   cart-handoff — that's a real "change direction" signal, not a bug to engineer around.
2. **Engine: Stagehand v3** (TypeScript, Playwright-based, handles nested iframes +
   closed shadow DOM, runs local, MIT). Rejected **browser-use/jev** (Python, breaks
   TS single-codebase reuse, jev MVP can't see iframes) and **Skyvern** (hosted/CV).
   Why it matters: checkout pages are iframe-soup; the engine must see into frames.
3. **Payment invariant: a human authenticates every payment.** No fully-unattended
   spend in v1. The agent drives; a human taps to confirm + passes 3DS/OTP. This keeps
   SCA satisfied by a present human and keeps the "delegating a friend" legal framing.
4. **Never type or transmit a raw PAN/CVV.** Drive native saved-card / Apple Pay /
   Link / network tokens instead. A test must fail if any code path types into a card
   or CVV field (the safety spine).
5. **Storage: Fondaco's own encrypted local store** on the user's machine (plan an
   AES-GCM encrypted file, key in a 0600 keyfile under `~/.fondaco`). NOT the OS
   keychain — Hermes/OpenClaw can run without an interactive login session, so the
   keychain is the wrong mechanism. NOT a hosted service. Storing your own card
   locally is a password-manager posture, not PCI custody (Fondaco is not a service
   holding other people's cards).
6. **Policy guard enforced at two model-proof choke points** (reuse Steelyard's
   default-deny engine): (a) nav-interception — the Driver blocks loading any domain
   not on the policy `merchant_domain` allowlist, in code, not by prompting; (b)
   pre-payment gate — `evaluatePolicy(intent)` must pass before any submit. Six layers,
   the model is trusted for none. `offer_category` is model-asserted → advisory, not a
   safety boundary; rely on domain allowlist + amount cap + human-sees-the-card.
7. **Agent-first return contract:** `checkout({ ..., idempotencyKey })` (blind re-call
   never double-charges) + discriminated-union returns with an explicit `next_action`
   (`RECEIPT`→done; `NEEDS_APPROVAL`/`NEEDS_MANUAL`→relay_and_wait, NOT retryable;
   `FAILED{retryable:false}`→stop; `expired`→restart). Plus `resume_after_approval`.
8. **OSS, not a business.** No revenue model to justify, no take-rate (the dominant
   rails charge $0 anyway). yt-dlp posture: ship code, user runs it.

## Legal framing (not legal advice, but settled enough to build)
Visa/Mastercard agentic-transaction rules bind merchants/acquirers, NOT cardholders;
a user buying their own goods with their own card isn't a party to the scheme rulebook.
"Delegating a friend" holds (Ninth Circuit, Perplexity v. Amazon, Aug 2026: an AI
agent is a tool, not a CFAA "person"). Real exposure is merchant ToS, EU/UK SCA (the
issuer can force a challenge a present human completes), and the user's own bank
cardholder agreement — all cleared by the v1 invariants (human authenticates; never
transmit the card). The only hot zone is fully-unattended spend, which v1 excludes.

## SCA / handoff UX
The approval card (merchant, amount, line items, expiry) is the one human-facing
surface, shared by 3DS / CAPTCHA / login / policy "ask above $X". Two paths: local
browser (Claude Code — pop the headful window, OS notify, human completes in place)
and remote (cloud harness — takeover link to phone + push). Pluggable notifier (OS
notif + bell default; optional user webhook). Settlement ≠ DOM "placed".

## Reuse map — Steelyard (how we built the pieces before)
Repo: https://github.com/steelyard-dev/steelyard-sdk (sibling dir:
`../steelyard-sdk` if cloned next to this one).
- **Buyer policy engine (copy):** `packages/core/src/policy-yaml/evaluate.ts`
  (+ `glob.ts`, `normalize.ts`, `schema.ts`). Default-deny YAML over a `PurchaseIntent`;
  `merchant_domain` globs, amount bounds, daily/weekly/monthly ledger caps; returns
  allowed / denied / approval_required / spend_limits_require_vault. For v1: vendor a
  copy into Fondaco (publish-vs-dep decision is SPE-204, post-v1).
- **Vault pattern:** `packages/buyer/src/vault/` (`vaultedCard`, `mandate.ts`).
- **browser-manual mode + BrowserManualSession:** the Driver extraction source.
- **Policy CLI:** `packages/cli/src/commands/policy/` (reference for `fondaco policy lint`).

## Current state (as of this handoff)
- **Repo:** this dir, git `main`, remote `origin` → https://github.com/interfacelabs/fondaco.git, PUSHED.
- **Committed:** `GOAL.md`, `.gitignore`, and a seed `package.json` (ESM, bun test,
  Stagehand + MCP SDK as optionalDependencies so the core/tests need no install).
- **Not built yet:** all of `src/`. Nothing in `src/` exists — the build was paused
  here on purpose for a clean handoff.
- **Linear:** project **Fondaco (P-SPE-5)** + a reference doc + 8 issues (SPE-198…205).
  SPE-198 (the spike) is the only Urgent.
- **Full design doc (local, deepest detail):**
  `~/.gstack/projects/steelyard-dev-steelyard-sdk/riccardo-main-design-20261128-232250.md`
  (may not exist on a different machine — Linear reference doc mirrors it).

## The one thing that needs the human
**Q1 (unresolved by any review): can Stagehand reliably trigger native saved-card /
Apple Pay / Link autofill to reach "order placed" without typing a PAN, on real
merchants?** Only a live run answers it. Everything else is built and proven on a
MOCK merchant with no real card. The live run is SPE-198, triggered by the user with
their own browser profile + card + a 3DS tap. Build the harness; leave the trigger.

## How to resume (suggested)
1. Read `GOAL.md` (success criteria SC1–SC9, build order, the checkout-flow steps).
2. Scaffold `src/` + the mock-merchant fixture; build the model-proof skeleton first
   (SPE-201 nav allowlist, SPE-200 return contract, SPE-203 no-PAN test), then the
   session machine + settlement on the mock (SPE-202, SPE-199).
3. Keep the testable core dependency-free (mock `BrowserDriver`); Stagehand + MCP SDK
   are adapters at the edges, not imported by tests.
4. **Commit after every task** (project convention).
5. Leave the live spike (SPE-198) as a one-command script for the user to run.

## Links
- Linear project: https://linear.app/speedrunlabs-ltd/project/fondaco-e78d0166ad13
- Linear reference doc: https://linear.app/speedrunlabs-ltd/document/fondaco-design-and-references-02dab97fe564
- Steelyard (reuse): https://github.com/steelyard-dev/steelyard-sdk
- This repo: https://github.com/interfacelabs/fondaco
