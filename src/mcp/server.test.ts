import { describe, expect, test } from "bun:test";
import { createFondacoMcpServer, FONDACO_TOOLS, handleCheckoutCall } from "./server.ts";
import { CHECKOUT_INPUT_SCHEMA, CHECKOUT_TOOL_NAME } from "./schema.ts";
import { CheckoutEngine, type DriverFactory } from "../checkout/checkout.ts";
import { MockBrowserDriver } from "../driver/mock-driver.ts";
import { happyPathMerchant } from "../mock/merchant.ts";
import { parsePolicy } from "../policy/parse.ts";
import type { CheckoutConstraints } from "../checkout/contract.ts";
import type { VaultPrefs } from "../vault/prefs.ts";

const prefs: VaultPrefs = {
  shipping: { name: "Ada", line1: "1 Way", city: "London", postal_code: "EC1A 1AA", country: "GB" },
  contact: { email: "ada@example.com" }
};
const policy = parsePolicy({
  version: "0.1",
  default: "deny",
  rules: [{ name: "mock", can: "buy", where: { merchant_domain: "mock.shop.test", currency: "USD", amount: { lte: 10000 } } }]
});

function makeEngine() {
  const driverFactory: DriverFactory = (allowlist) => new MockBrowserDriver(happyPathMerchant(), allowlist);
  return new CheckoutEngine({ driverFactory });
}
const constraintsProvider = (): CheckoutConstraints => ({ policy: [policy], prefs });

// The MCP SDK is an optional dependency; the round-trip test needs it installed.
// Schema + handler tests below do NOT need it, preserving "tests run zero-install".
let sdkAvailable = true;
try {
  await import("@modelcontextprotocol/sdk/server/index.js");
} catch {
  sdkAvailable = false;
}
const describeSdk = sdkAvailable ? describe : describe.skip;

describe("MCP tool surface (SC1)", () => {
  test("exposes exactly one tool, named checkout", () => {
    expect(FONDACO_TOOLS.length).toBe(1);
    expect(FONDACO_TOOLS[0]!.name).toBe(CHECKOUT_TOOL_NAME);
  });

  test("every input field carries a description, and the schema has examples", () => {
    const props = (CHECKOUT_INPUT_SCHEMA as any).properties;
    for (const key of Object.keys(props)) {
      // each property either has its own description or (for target) a oneOf of described variants
      expect(typeof props[key].description).toBe("string");
    }
    expect(Array.isArray((CHECKOUT_INPUT_SCHEMA as any).examples)).toBe(true);
    expect((CHECKOUT_INPUT_SCHEMA as any).examples.length).toBeGreaterThan(0);
    // a few per-field examples exist
    expect(props.idempotencyKey.examples.length).toBeGreaterThan(0);
    expect(props.target.oneOf[0].properties.query.examples.length).toBeGreaterThan(0);
  });
});

describeSdk("MCP server round-trip over in-memory transport (SC1)", () => {
  test("lists one tool and drives a checkout to NEEDS_APPROVAL", async () => {
    const server = await createFondacoMcpServer({ engine: makeEngine(), constraintsProvider });
    const { InMemoryTransport } = await import("@modelcontextprotocol/sdk/inMemory.js");
    const { Client } = await import("@modelcontextprotocol/sdk/client/index.js");
    const [clientT, serverT] = InMemoryTransport.createLinkedPair();
    const client = new Client({ name: "test", version: "0" });
    await Promise.all([server.connect(serverT), client.connect(clientT)]);

    const tools = await client.listTools();
    expect(tools.tools.length).toBe(1);
    expect(tools.tools[0]!.name).toBe("checkout");

    const res = await client.callTool({
      name: "checkout",
      arguments: { idempotencyKey: "k1", target: { kind: "product_query", startUrl: "https://mock.shop.test/", query: "Blue Widget" } }
    });
    const structured = (res as any).structuredContent;
    expect(structured.status).toBe("NEEDS_APPROVAL");
    expect(structured.resumeToken).toBeTruthy();

    await client.close();
    await server.close();
  });
});

describe("handleCheckoutCall (transport-free)", () => {
  test("requires idempotencyKey", async () => {
    await expect(handleCheckoutCall(makeEngine(), constraintsProvider, {} as any)).rejects.toThrow(/idempotencyKey/);
  });

  test("start → NEEDS_APPROVAL emits a resume_after_approval event; resume → RECEIPT", async () => {
    const engine = makeEngine();
    const start = await handleCheckoutCall(engine, constraintsProvider, {
      idempotencyKey: "k2",
      target: { kind: "product_query", startUrl: "https://mock.shop.test/", query: "Blue Widget" }
    });
    expect(start.result.status).toBe("NEEDS_APPROVAL");
    expect(start.event?.method).toContain("resume_after_approval");
    if (start.result.status !== "NEEDS_APPROVAL") throw new Error("unreachable");

    const done = await handleCheckoutCall(engine, constraintsProvider, {
      idempotencyKey: "k2",
      resumeToken: start.result.resumeToken
    });
    expect(done.result.status).toBe("RECEIPT");
  });
});
