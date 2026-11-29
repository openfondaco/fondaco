# Fondaco

**Self-hosted, open-source checkout for AI agents.** An agent calls one tool —
`checkout(target, constraints)` — and Fondaco drives a *real browser* to complete
a purchase on an arbitrary merchant, under your spending policy, **with you
authenticating every payment**.

Fondaco is a Python library + an agent-facing [MCP](https://modelcontextprotocol.io)
server. You run it on your own machine, with your own card. It is **not a business,
not a payment service, and never holds anyone else's card.** Think `yt-dlp`, not a
SaaS: ship the code, you run it.

**Pluggable browser engine.** Behind one `BrowserDriver` interface, Fondaco ships
two engines: **jev-ultrafast** (TypeSafe — the default; indexed-action, screenshot-
free, drives a real checkout in seconds) and **browser-use** (the fallback; vision-
based, self-launching). jev needs a Chrome reachable over CDP + a `TYPESAFE_API_KEY`;
if either is missing, Fondaco falls back to browser-use automatically. Pick one with
`--engine {jev,browseruse}`.

```
agent ──checkout()──▶ Fondaco ──browser-use──▶ real browser ──▶ "order placed"
                        │
                        ├─ spending policy (default-deny, in code)
                        ├─ you authenticate the payment (tap / 3DS)
                        └─ never types a raw card number
```

## The invariants (what keeps this safe)

1. **A human authenticates every payment.** No fully-unattended spend. The agent
   drives the browser; *you* tap to confirm and complete any 3DS/OTP.
2. **Never type or transmit a raw PAN/CVV.** Fondaco drives native saved-card /
   Apple Pay / Shop Pay / Link buttons. A test fails if any code path types into a
   card or CVV field. A raw-PAN-only merchant yields `NEEDS_MANUAL`.
3. **Policy is enforced in code at two choke points**, trusted to the model for
   neither: (a) the browser cannot navigate to any domain outside your policy's
   `merchant_domain` allowlist; (b) no payment submits unless `evaluate_policy`
   returns `allowed`/`approval_required` first. Default-deny.
4. **Settlement ≠ "order placed".** A result reports paid only on a confirmed
   settlement signal; a DOM "placed" with no settlement, a CVV re-prompt, or a PSP
   fraud-hold each return a non-success.
5. **Your card prefs live in an encrypted local store** (`~/.fondaco`,
   AES-256-GCM, 0600 keyfile) — not the OS keychain, not a hosted service. There
   is no PAN in it anyway (only shipping/contact + a non-secret saved-card ref).

## Why browser-use

Checkout pages are iframe/portal soup. browser-use's full-DOM / injected-JS
element detection drives portal/drawer SPAs and reaches first-party hosted
checkout past third-party wallet redirects — where an accessibility-snapshot
engine stalls (see the SPE-198 spike). It runs a local Chrome and is Python, so
Fondaco is a single Python codebase end to end.

## Install

```bash
uv pip install fondaco          # or: pip install fondaco
```

The core library + tests run with **no browser engine installed** (they use a mock
driver). browser-use + mcp are pulled for live runs / the MCP server.

## The one tool: `checkout`

Every call returns a tagged result with an explicit `next_action`:

| status           | next_action       | what the agent does                              |
|------------------|-------------------|--------------------------------------------------|
| `RECEIPT`        | `done`            | settled — stop                                   |
| `NEEDS_APPROVAL` | `relay_and_wait`  | show the approval card; human authenticates; call again with `resume_token` |
| `NEEDS_MANUAL`   | `relay_and_wait`  | merchant stack can't be auto-driven              |
| `DENIED`         | `stop`            | policy hard-stop — terminal                      |
| `FAILED`         | `stop` / `retry`  | `retryable` says which                           |
| `EXPIRED`        | `restart`         | handoff timed out — start over                   |

`checkout(idempotency_key=…)` is **idempotent**: a blind re-call with the same key
never creates a second order. To authenticate a pending payment, call again with
the `resume_token` from the `NEEDS_APPROVAL` result.

### Library

```python
from fondaco.checkout.engine import CheckoutEngine
from fondaco.checkout.contract import CheckoutInput, ProductQuery, CheckoutConstraints

engine = CheckoutEngine(driver_factory)           # mock in tests, browser-use live
res = await engine.checkout(CheckoutInput(target=..., constraints=..., idempotency_key="order-1"))
if res.status == "NEEDS_APPROVAL":
    # relay res.approval to the human; after they authenticate:
    done = await engine.resume_after_approval(res.resume_token)
```

### MCP server

```bash
fondaco serve --policy ./fondaco.policy.json
```

Exposes exactly one tool, `checkout`, with a self-describing schema (per-field
descriptions + examples). Policy and vault prefs load from local config — an agent
can never supply its own policy.

## Setup for real purchases

A **profile** is one person's stored identity — shipping + billing address, email,
and one or more *non-secret* card references (brand + last4 + label; never a PAN).
It's sealed in the encrypted vault; you can keep several.

```bash
cp examples/fondaco.policy.example.json ./fondaco.policy.json   # edit the allowlist
cp examples/profile.example.json ./me.json                     # then edit (addresses, email, cards)
fondaco profile import ./me.json        # seals it into ~/.fondaco (0600)
fondaco profile list
fondaco policy lint ./fondaco.policy.json
```

Use a profile (and optionally which card) on any run: `--profile personal --card visa-personal`.

### Config file

Put the common settings in `fondaco.toml` (or `fondaco.config.json`, or
`~/.fondaco/config.toml`) so you don't repeat flags — CLI flags override it:

```toml
engine = "jev"                 # fallback = "browseruse" if jev's prereqs are missing
cdp_url = "http://localhost:9222"
gate_on_final_total = true     # check the cap against the FINAL (post-shipping) total
profile = "personal"
card = "visa-personal"
policy = "./fondaco.policy.json"
```

Then just `fondaco spike <url>` (or `fondaco serve`). See `examples/fondaco.config.example.toml`.

## The live spike — you run this

```bash
fondaco spike https://a-real-merchant/cart --policy ./fondaco.policy.json
# or search for a product:
fondaco spike https://a-real-merchant/ --query "the thing" --policy ./fondaco.policy.json
```

Opens a headful browser, drives to the payment step, shows the approval card,
waits for you to authenticate, then reports whether it reached a confirmed
settlement — plus per-phase timing. Never run automatically.

## Development

```bash
uv venv && uv pip install -e '.[dev]'
pytest -q
```

## License

MIT. Portions of the policy engine are vendored from the Steelyard SDK (also MIT).
