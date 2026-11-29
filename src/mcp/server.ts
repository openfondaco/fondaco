// The agent-facing MCP server (SC1). Exposes exactly ONE tool, `checkout`, and
// emits a `resume_after_approval` event when a call pauses for the human. Policy
// and vault prefs come from the user's LOCAL config via a constraints provider,
// never from the agent — so an agent can't widen its own spending policy.
//
// @modelcontextprotocol/sdk is an optional dependency: this module is only
// imported at the MCP edge (CLI `fondaco serve`), never by the core or tests
// that run with zero install. The import is dynamic so the core stays loadable
// without the SDK present.
import { CheckoutEngine } from "../checkout/checkout.ts";
import type { CheckoutConstraints, CheckoutResult, CheckoutTarget } from "../checkout/contract.ts";
import { CHECKOUT_INPUT_SCHEMA, CHECKOUT_TOOL_DESCRIPTION, CHECKOUT_TOOL_NAME, RESUME_EVENT } from "./schema.ts";

export interface FondacoMcpOptions {
  engine: CheckoutEngine;
  /** Loads the user's local policy + vault prefs for a fresh checkout. */
  constraintsProvider: () => CheckoutConstraints | Promise<CheckoutConstraints>;
}

interface ToolDefinition {
  name: string;
  description: string;
  inputSchema: unknown;
}

/** The complete tool surface — exactly one tool. Exported so SC1 can assert it. */
export const FONDACO_TOOLS: ToolDefinition[] = [
  { name: CHECKOUT_TOOL_NAME, description: CHECKOUT_TOOL_DESCRIPTION, inputSchema: CHECKOUT_INPUT_SCHEMA }
];

type CheckoutToolInput = {
  idempotencyKey: string;
  target?: CheckoutTarget;
  resumeToken?: string;
};

/**
 * Route one tool call to the engine. Exported (transport-free) so it can be
 * unit-tested directly and reused by any transport. Returns the CheckoutResult
 * plus an optional event to emit.
 */
export async function handleCheckoutCall(
  engine: CheckoutEngine,
  constraintsProvider: FondacoMcpOptions["constraintsProvider"],
  input: CheckoutToolInput
): Promise<{ result: CheckoutResult; event?: { method: string; params: unknown } }> {
  if (!input || typeof input.idempotencyKey !== "string" || input.idempotencyKey.length === 0) {
    throw new Error("idempotencyKey is required");
  }

  let result: CheckoutResult;
  if (input.resumeToken) {
    result = await engine.resumeAfterApproval(input.resumeToken);
  } else {
    if (!input.target) throw new Error("target is required to start a checkout (or pass resumeToken to resume)");
    const constraints = await constraintsProvider();
    result = await engine.checkout({ target: input.target, constraints, idempotencyKey: input.idempotencyKey });
  }

  if (result.status === "NEEDS_APPROVAL") {
    return {
      result,
      event: { method: RESUME_EVENT, params: { resumeToken: result.resumeToken, approval: result.approval, idempotencyKey: result.idempotencyKey } }
    };
  }
  return { result };
}

/**
 * Build the low-level MCP Server (not yet connected to a transport). Dynamically
 * imports the SDK so the core remains importable without it installed.
 */
export async function createFondacoMcpServer(opts: FondacoMcpOptions) {
  const { Server } = await import("@modelcontextprotocol/sdk/server/index.js");
  const { CallToolRequestSchema, ListToolsRequestSchema } = await import("@modelcontextprotocol/sdk/types.js");

  const server = new Server(
    { name: "fondaco", version: "0.0.1" },
    { capabilities: { tools: {}, logging: {} } }
  );

  server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: FONDACO_TOOLS }));

  server.setRequestHandler(CallToolRequestSchema, async (request) => {
    if (request.params.name !== CHECKOUT_TOOL_NAME) {
      throw new Error(`unknown tool: ${request.params.name}`);
    }
    const { result, event } = await handleCheckoutCall(
      opts.engine,
      opts.constraintsProvider,
      (request.params.arguments ?? {}) as CheckoutToolInput
    );
    if (event) {
      // Fire-and-forget: tell clients that support it a human handoff is pending.
      void server.notification(event as { method: string; params?: Record<string, unknown> }).catch(() => {});
    }
    return {
      content: [{ type: "text", text: JSON.stringify(result, null, 2) }],
      structuredContent: result as unknown as Record<string, unknown>,
      isError: result.status === "FAILED" || result.status === "DENIED"
    };
  });

  return server;
}

/** Connect the server to stdio — the entry point used by `fondaco serve`. */
export async function serveStdio(opts: FondacoMcpOptions): Promise<void> {
  const server = await createFondacoMcpServer(opts);
  const { StdioServerTransport } = await import("@modelcontextprotocol/sdk/server/stdio.js");
  await server.connect(new StdioServerTransport());
}
