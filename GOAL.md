# GOAL: Fondaco v1 — built autonomously, zero input required

**The goal:** a coding agent builds Fondaco v1 to the success criteria below **without asking the user a single question.** Every decision is already made (see Decisions). If something seems ambiguous, take the documented default and record the assumption in the PR — do not stop to ask.

> **New session? Read `CONTEXT.md` first** for the full background and the why behind every decision, then this file for what to build. Don't re-litigate decisions already made there.

## Autonomy boundary (read first)
The **build** is fully autonomous. Exactly ONE thing cannot be: a live real-card checkout on a real merchant (SPE-198) needs the user's own card, device, and a 3DS tap — that is physically not automatable and is not part of this goal's "done."

So v1-done = **everything built and green against a local mock-merchant fixture**, plus a single one-command script the user runs later for the live spike. Build the harness; leave the trigger. Never ask the user to intervene mid-build; if a step would need their card/device, mock it and move on.

## Links
- Linear project: **Fondaco (P-SPE-5)** — https://linear.app/speedrunlabs-ltd/project/fondaco-e78d0166ad13
- Reference doc (decisions + reuse map): https://linear.app/speedrunlabs-ltd/document/fondaco-design-and-references-02dab97fe564
- Full design doc (local): `~/.gstack/projects/steelyard-dev-steelyard-sdk/riccardo-main-design-20261128-232250.md`
- Reuse source (Steelyard): https://github.com/steelyard-dev/steelyard-sdk
- Issues: SPE-198 (spike, Urgent), SPE-199 (settlement), SPE-200 (return contract), SPE-201 (nav allowlist), SPE-202 (session machine), SPE-203 (no-PAN test), SPE-204 (policy boundary), SPE-205 (perf).

## What Fondaco is
Open-source (MIT), self-hosted TypeScript library + agent-facing MCP server. An AI agent calls `checkout(target, constraints)`; Fondaco drives a real browser (Stagehand v3) toward "order placed" on an arbitrary merchant, under a spending policy, with a human authenticating each payment. Not a business, not a payment service — the user runs it on their own machine with their own card.

## Checkout flow — what the Driver must actually do
This is the core mechanic. Against the `BrowserDriver` interface (so it runs on the mock merchant in tests), `checkout()` executes:
1. **Open** the start URL (from `target`: a merchant home, a product URL, or a cart URL).
2. **Search** for the product (when `target` is a product query) and **pick the right result** — match on title + price/variant, not just the first hit; if ambiguous, return `needs_approval` with the candidates for the human to pick.
3. **Add to cart** and go to the cart/checkout.
4. **Fill the forms** — shipping + contact from the vault prefs (never invent data; if a required field has no pref, pause to the human).
5. **Select the payment method** — prefer the native saved-card / Apple Pay / Link button; NEVER fill a raw PAN/CVV field (the no-PAN invariant blocks it). If only a raw-PAN form exists, return `needs_manual`.
6. **Extract the order total + line items** → build the `PurchaseIntent`.
7. **Pre-payment gate** — `evaluatePolicy(intent)`; `denied` hard-stops, otherwise proceed to the payment step, which pauses to the human (`needs_approval`) for authentication/3DS.
8. **Resume + confirm settlement** — on `resume_after_approval`, finish and report `paid` only on a confirmed settlement signal (not DOM "placed").

Every navigation is checked against the policy allowlist first (SPE-201). The live run of steps 1-5 on a REAL merchant is the human-gated spike (SPE-198); all of it is proven on the mock merchant without a real card.

## Decisions (pre-made — do NOT re-litigate or ask)
1. **Shape:** autonomous no-PAN checkout (not cart-handoff). Kept knowingly.
2. **Engine:** Stagehand v3 (TS, local Chrome). NOT browser-use/jev (Python), NOT Skyvern. Stealth (Patchright/Camoufox) deferred until a WAF blocks — do not add it in v1.
3. **Payment invariant:** a human authenticates every payment; no fully-unattended spend. Never type or transmit a raw PAN/CVV.
4. **Storage:** Fondaco's own encrypted local store on the user's machine. NOT the OS keychain. NOT a hosted service.
5. **Policy:** reuse Steelyard's `packages/core/src/policy-yaml/evaluate.ts` (default-deny). For v1, **vendor a copy** into the repo (decide-published-dep later = SPE-204); do not block v1 on publishing.
6. **Return contract:** `checkout({ ..., idempotencyKey })`; discriminated-union returns with explicit `next_action` (`RECEIPT`→done; `NEEDS_APPROVAL`/`NEEDS_MANUAL`→relay_and_wait, not retryable; `FAILED{retryable:false}`→stop; `expired`→restart). Plus `resume_after_approval(resumeToken)`.
7. **Package name:** `fondaco` (confirmed free on npm; verify domain separately, not a build blocker).

## Success criteria (all must pass; all verifiable without the user's card)
- **SC1 — Package & MCP boot.** `fondaco` builds; the MCP server starts and exposes exactly one tool, `checkout`, plus the `resume_after_approval` event. The tool's JSON schema has rich per-field descriptions + one example each (an agent needs no README to call it right).
- **SC2 — Return contract.** `checkout` accepts `idempotencyKey`; a repeated call with the same key never produces a second order (idempotent). Every return is a discriminated union carrying `next_action`. Unit-tested, including the `expired`→restart and `NEEDS_APPROVAL`→not-retryable paths.
- **SC3 — Policy guard, two choke points.** (a) Navigation to a domain outside the policy `merchant_domain` allowlist is blocked by the Driver in code (not by prompting). (b) No purchase submits without `evaluatePolicy` returning allowed/approval_required first; `denied` hard-stops. Default-deny. Tested against fixtures.
- **SC4 — no-PAN/no-CVV invariant.** A test fails if any code path types into a card or CVV field. Green.
- **SC5 — Session machine.** `CheckoutSession` owns browser + resumeToken + expiry across the handoff; `NEEDS_APPROVAL`→wait→`resume_after_approval` works; expiry returns a retriable "expired" state. Tested.
- **SC6 — Settlement ≠ DOM.** The result reports `paid` only on a confirmed settlement signal; a DOM "placed" with no settlement, a CVV-required page, or a simulated fraud-hold each return non-success. Tested against the mock merchant.
- **SC7 — End-to-end on a MOCK merchant.** A test harness ships a local fake checkout page (happy path + a simulated 3DS challenge + an unsupported-stack case). A demo agent completes a mocked purchase end-to-end: drive → policy-gate → NEEDS_APPROVAL → simulated human approve → settlement confirm → `RECEIPT`. No real card, no network to a real merchant.
- **SC8 — Live-spike harness, one command.** A documented `fondaco spike <merchant-url>` (or equivalent) that a human runs with their own browser profile + card to answer Q1 (reach "order placed" via native autofill, no PAN typed). Built and documented; NOT run as part of this goal.
- **SC9 — Ship hygiene.** MIT license, README (install + the one-tool contract + the human-authenticates model + "not a payment service" posture), CI green (build + all tests), repo scaffolded. No stealth layer, no PAN-custody mode (both out of v1 scope).

## NOT in scope (do not build)
- Stealth / anti-bot layer (until a WAF actually blocks).
- PAN-custody mode.
- The ≥20-merchant coverage measurement (follow-up after the one-merchant spike).
- Remote/cloud takeover transport beyond a documented interface stub (local-browser path is the v1 focus).
- Any hosted service, account system, or billing.

## Build order
Follow Linear priority: **SPE-201 + SPE-200 + SPE-203 first** (the model-proof skeleton: allowlist, return contract, invariant test), then **SPE-202 + SPE-199** (session machine + settlement) proven on the **SPE-198 mock fixture**, then **SPE-205** (perf capture wired, runs during the live spike). **SPE-204** (policy publish-vs-vendor) is resolved for v1 as "vendor"; revisit post-v1. The live run of SPE-198 is the user's single trigger, after SC1–SC7 are green.

## Done means
SC1–SC7 and SC9 green with zero questions asked of the user; SC8 built and documented. Hand back a PR + a one-line "run `fondaco spike` when you want the Q1 answer."
