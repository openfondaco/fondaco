# Fondaco

**Self-hosted, open-source checkout for AI agents.** An agent calls one tool —
`checkout(target, constraints)` — and Fondaco drives a *real browser* to complete
a purchase on an arbitrary merchant, under your spending policy, **with you
authenticating every payment**.

Fondaco is a library + an agent-facing [MCP](https://modelcontextprotocol.io)
server. You run it on your own machine, with your own card. It is **not a
business, not a payment service, and never holds anyone else's card.** Think
`yt-dlp`, not a SaaS: ship the code, you run it.

```
agent ──checkout()──▶ Fondaco ──Stagehand──▶ real browser ──▶ "order placed"
                        │
                        ├─ spending policy (default-deny, in code)
                        ├─ you authenticate the payment (tap / 3DS)
                        └─ never types a raw card number
```

## Why it exists

In-agent retail checkout is an open lane for a **self-hosted, protocol-neutral,
own-your-stack** tool. Fondaco takes that lane: no hosted wallet, no merchant
feed, no take-rate. Your policy, your card, your machine.

## The invariants (what keeps this safe)

1. **A human authenticates every payment.** No fully-unattended spend. The agent
   drives the browser; *you* tap to confirm and complete any 3DS/OTP. This keeps
   SCA satisfied by a present human.
2. **Never type or transmit a raw PAN/CVV.** Fondaco drives native saved-card /
   Apple Pay / Link buttons. A test fails if any code path types into a card or
   CVV field. If a merchant only offers a blank card-number form, you get
   `NEEDS_MANUAL` — never a typed card.
3. **Policy is enforced in code at two choke points**, and the model is trusted
   for neither: (a) the browser cannot navigate to any domain outside your
   policy's `merchant_domain` allowlist; (b) no payment submits unless
   `evaluatePolicy` returns `allowed`/`approval_required` first. Default-deny.
4. **Settlement ≠ "order placed".** A result reports `paid` only on a confirmed
   settlement signal. A DOM "placed" with no settlement, a CVV re-prompt, or a
   PSP fraud-hold each return a non-success.
5. **Your card prefs live in an encrypted local store** (`~/.fondaco`,
   AES-256-GCM, 0600 keyfile) — not the OS keychain, not a hosted service. There
   is no PAN in it anyway (only shipping/contact + a non-secret saved-card
   reference).

## Install

```bash
bun add fondaco          # or: npm i fondaco
```

The core library and its tests run with **zero extra install** (they use a mock
browser). Install the optional peers to run for real:

```bash
bun add @browserbasehq/stagehand @modelcontextprotocol/sdk
```

## The one tool: `checkout`

Every call returns a discriminated union carrying an explicit `next_action`, so
an agent never has to guess what to do next:

| status           | next_action       | what the agent does                              |
|------------------|-------------------|--------------------------------------------------|
| `RECEIPT`        | `done`            | settled — stop                                   |
| `NEEDS_APPROVAL` | `relay_and_wait`  | show the approval card; human authenticates; then call again with `resumeToken` |
| `NEEDS_MANUAL`   | `relay_and_wait`  | merchant stack can't be auto-driven; human finishes in the browser |
| `DENIED`         | `stop`            | policy hard-stop — terminal                      |
| `FAILED`         | `stop` / `retry`  | `retryable` says which                           |
| `EXPIRED`        | `restart`         | handoff timed out — start over                   |

`checkout({ …, idempotencyKey })` is **idempotent**: a blind re-call with the
same key never creates a second order. To authenticate a pending payment, call
again with the `resumeToken` from the `NEEDS_APPROVAL` result
(`resume_after_approval`).

### Library

```ts
import { CheckoutEngine } from "fondaco";

const engine = new CheckoutEngine({ driverFactory /* mock or Stagehand */ });
const res = await engine.checkout({ target, constraints, idempotencyKey: "order-1" });
if (res.status === "NEEDS_APPROVAL") {
  // relay res.approval to the human; after they authenticate:
  const done = await engine.resumeAfterApproval(res.resumeToken);
}
```

Run the end-to-end demo on the mock merchant (no card, no network):

```bash
bun run examples/demo-agent.ts
```

### MCP server

```bash
fondaco serve --policy ./fondaco.policy.json
```

Exposes exactly one tool, `checkout`, with a fully self-describing JSON schema
(per-field descriptions + examples). Your policy and vault prefs are loaded from
local config — an agent can never supply its own policy over the wire.

## Setup for real purchases

```bash
# 1. Write a spending policy (see examples/fondaco.policy.example.json)
cp examples/fondaco.policy.example.json ./fondaco.policy.json

# 2. Seal your shipping/contact prefs into the encrypted vault
cp examples/prefs.example.json ./my-prefs.json   # then edit
fondaco vault import ./my-prefs.json

# 3. Validate the policy
fondaco policy lint ./fondaco.policy.json
```

## The live spike (SPE-198) — you run this

One open question can only be answered by a real run: **can Stagehand reliably
trigger native saved-card / Apple Pay / Link autofill to reach "order placed"
without typing a PAN, on real merchants?** The harness is built; you pull the
trigger with your own browser profile + card + a 3DS tap:

```bash
fondaco spike https://a-real-merchant.example/cart --policy ./fondaco.policy.json
# or search for a product:
fondaco spike https://a-real-merchant.example/ --query "the thing" --policy ./fondaco.policy.json
```

It opens a **headful** browser, drives to the payment step, shows you the
approval card, waits for you to authenticate, then reports whether it reached a
confirmed settlement — plus per-phase timing. It prints a JSON report you can
keep. It is **never run automatically**; it's the one thing a human must do.

## Scope (v1)

In: autonomous no-PAN checkout, local Chrome via Stagehand, local browser
handoff, encrypted local vault, the one-tool MCP contract. **Not** in v1:
anti-bot/stealth layers, a PAN-custody mode, remote/cloud takeover transport
beyond a stub, any hosted service or billing.

## Development

```bash
bun install
bun run typecheck
bun test
```

## Legal posture (not legal advice)

You buying your own goods with your own card, delegating the mechanics to a tool
you run, is a password-manager/"delegating a friend" posture — not participation
in the card-scheme rulebook (which binds merchants and acquirers). The v1
invariants (a present human authenticates; the card is never transmitted by
Fondaco) are what keep it there. Fully-unattended spend is explicitly out of
scope.

## License

MIT. Portions of the policy engine are vendored from the Steelyard SDK (also MIT).
