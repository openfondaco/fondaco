import pytest

from fondaco.checkout.contract import CheckoutConstraints
from fondaco.checkout.engine import CheckoutEngine
from fondaco.driver.mock_driver import MockBrowserDriver
from fondaco.mcp.server import TargetInput, create_server, handle_checkout
from fondaco.mock.merchant import happy_path_merchant
from fondaco.policy.parse import parse_policy
from fondaco.vault.prefs import ContactPrefs, ShippingPrefs, VaultPrefs

PREFS = VaultPrefs(
    shipping=ShippingPrefs(name="Ada", line1="1 Way", city="London", postal_code="EC1A 1AA", country="GB"),
    contact=ContactPrefs(email="ada@example.com"),
)
POLICY = parse_policy(
    {"version": "0.1", "default": "deny", "rules": [{"name": "mock", "can": "buy", "where": {"merchant_domain": "mock.shop.test", "currency": "USD", "amount": {"lte": 10000}}}]}
)


def make_engine():
    async def factory(allowlist, target):
        return MockBrowserDriver(happy_path_merchant(), allowlist)

    return CheckoutEngine(factory)


def provider() -> CheckoutConstraints:
    return CheckoutConstraints(policy=[POLICY], prefs=PREFS)


# -- SC1 tool surface -----------------------------------------------------

async def test_exposes_exactly_one_tool_named_checkout():
    server = create_server(make_engine(), provider)
    tools = await server.list_tools()
    assert len(tools) == 1
    assert tools[0].name == "checkout"


async def test_tool_schema_has_field_descriptions_and_examples():
    server = create_server(make_engine(), provider)
    tools = await server.list_tools()
    schema = tools[0].input_schema
    props = schema["properties"]
    assert "idempotency_key" in props and props["idempotency_key"].get("description")
    assert props["idempotency_key"].get("examples")


async def test_round_trip_call_tool_reaches_needs_approval():
    server = create_server(make_engine(), provider)
    result = await server.call_tool(
        "checkout",
        {"idempotency_key": "k1", "target": {"kind": "product_query", "start_url": "https://mock.shop.test/", "query": "Blue Widget"}},
    )
    # call_tool returns (content, structured) or a result object depending on SDK;
    # normalize to the structured dict.
    structured = _structured(result)
    assert structured["status"] == "NEEDS_APPROVAL"
    assert structured["resume_token"]


# -- transport-free handler ----------------------------------------------

async def test_handle_requires_idempotency_key():
    with pytest.raises(ValueError, match="idempotency_key"):
        await handle_checkout(make_engine(), provider, "", None, None)


async def test_handle_start_then_resume():
    engine = make_engine()
    start = await handle_checkout(engine, provider, "k2", TargetInput(kind="product_query", start_url="https://mock.shop.test/", query="Blue Widget"), None)
    assert start.status == "NEEDS_APPROVAL"
    done = await handle_checkout(engine, provider, "k2", None, start.resume_token)
    assert done.status == "RECEIPT"


def _structured(result):
    # MCPServer.call_tool may return a tuple (content_list, structured) or a
    # CallToolResult with .structured_content; handle both.
    if isinstance(result, tuple):
        return result[1]
    if hasattr(result, "structured_content"):
        return result.structured_content
    return result
