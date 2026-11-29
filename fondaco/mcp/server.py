"""The agent-facing MCP server (SC1). Exposes exactly ONE tool, `checkout`.
Policy and vault prefs come from the user's LOCAL config via a constraints
provider, never from the agent — so an agent can't widen its own spending policy.
Resume after a NEEDS_APPROVAL handoff is done by calling the same tool again with
`resume_token` (resume_after_approval).
"""
from __future__ import annotations

import inspect
from dataclasses import asdict
from typing import Annotated, Any, Awaitable, Callable, Optional, Union

from pydantic import BaseModel, Field

from ..checkout.contract import (
    CartUrl,
    CheckoutConstraints,
    CheckoutInput,
    CheckoutResult,
    CheckoutTarget,
    ProductQuery,
    ProductUrl,
)
from ..checkout.engine import CheckoutEngine

CHECKOUT_TOOL_DESCRIPTION = (
    "Complete a purchase in a real browser on an arbitrary merchant, under the user's local spending "
    "policy, with a human authenticating the payment.\n\n"
    "Returns a discriminated result with an explicit next_action:\n"
    "- RECEIPT (done): settled. Stop.\n"
    "- NEEDS_APPROVAL (relay_and_wait): show the approval card to the human, wait for them to "
    "authenticate, then call this tool again with the returned resume_token. NOT a retry.\n"
    "- NEEDS_MANUAL (relay_and_wait): the merchant's stack can't be driven automatically.\n"
    "- DENIED / FAILED (stop): terminal. FAILED(retry): transient. EXPIRED (restart): handoff timed out.\n\n"
    "Idempotent: a blind re-call with the same idempotency_key never creates a second order."
)


class TargetInput(BaseModel):
    kind: Annotated[str, Field(description="One of: product_query, product_url, cart_url.")]
    start_url: Annotated[Optional[str], Field(None, description="product_query: merchant page to open first. Must be on the policy allowlist.", examples=["https://shop.example.com/"])]
    query: Annotated[Optional[str], Field(None, description="product_query: product search text.", examples=["Blue Widget 500ml"])]
    url: Annotated[Optional[str], Field(None, description="product_url/cart_url: the page URL. Must be on the policy allowlist.", examples=["https://shop.example.com/products/blue-widget"])]
    expected_price: Annotated[Optional[int], Field(None, description="product_query: expected unit price in MINOR units (cents) to disambiguate.", examples=[2499])]
    expected_variant: Annotated[Optional[str], Field(None, description="product_query: variant to disambiguate (size/color).", examples=["Blue"])]


ConstraintsProvider = Callable[[], Union[CheckoutConstraints, Awaitable[CheckoutConstraints]]]


def _to_target(t: TargetInput) -> CheckoutTarget:
    if t.kind == "product_query":
        return ProductQuery(start_url=t.start_url or "", query=t.query or "", expected_price=t.expected_price, expected_variant=t.expected_variant)
    if t.kind == "product_url":
        return ProductUrl(url=t.url or "")
    if t.kind == "cart_url":
        return CartUrl(url=t.url or "")
    raise ValueError(f"unknown target kind: {t.kind}")


async def handle_checkout(
    engine: CheckoutEngine,
    constraints_provider: ConstraintsProvider,
    idempotency_key: str,
    target: Optional[TargetInput],
    resume_token: Optional[str],
) -> CheckoutResult:
    """Transport-free routing — unit-testable without an MCP transport."""
    if not idempotency_key:
        raise ValueError("idempotency_key is required")
    if resume_token:
        return await engine.resume_after_approval(resume_token)
    if target is None:
        raise ValueError("target is required to start a checkout (or pass resume_token to resume)")
    constraints = constraints_provider()
    if inspect.isawaitable(constraints):
        constraints = await constraints
    return await engine.checkout(CheckoutInput(target=_to_target(target), constraints=constraints, idempotency_key=idempotency_key))


def create_server(engine: CheckoutEngine, constraints_provider: ConstraintsProvider):
    """Build the MCPServer with exactly one tool, `checkout`."""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("fondaco")

    @server.tool(name="checkout", description=CHECKOUT_TOOL_DESCRIPTION)
    async def checkout(  # noqa: D401
        idempotency_key: Annotated[str, Field(description="Caller-chosen stable key. A re-call with the same key never creates a second order. Required.", examples=["order-2026-11-29-abc123"])],
        target: Annotated[Optional[TargetInput], Field(description="What to buy. Omit when resuming.")] = None,
        resume_token: Annotated[Optional[str], Field(description="Present ONLY to resume a NEEDS_APPROVAL handoff after the human authenticated.", examples=["7b1c2d3e-4f56-7890-abcd-ef0123456789"])] = None,
    ) -> dict[str, Any]:
        result = await handle_checkout(engine, constraints_provider, idempotency_key, target, resume_token)
        return asdict(result)

    return server


async def serve_stdio(engine: CheckoutEngine, constraints_provider: ConstraintsProvider) -> None:
    server = create_server(engine, constraints_provider)
    await server.run_stdio_async()
