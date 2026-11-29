#!/usr/bin/env bun
// The `fondaco` CLI. Self-hosted: everything runs on the user's machine.
//   fondaco serve [--policy <file>]            start the MCP server (stdio)
//   fondaco spike <url> [--query <q>] [...]    run the live checkout spike (SPE-198)
//   fondaco policy lint <file>                 validate a policy file (JSON or YAML)
//   fondaco vault import <prefs.json>          seal shipping/contact prefs into the vault
import { readFileSync } from "node:fs";
import { CheckoutEngine } from "./checkout/checkout.ts";
import type { CheckoutConstraints } from "./checkout/contract.ts";
import { parsePolicy, type ParsedPolicyDocument } from "./policy/parse.ts";
import { VaultStore } from "./vault/store.ts";
import type { VaultPrefs } from "./vault/prefs.ts";

const HELP = `fondaco — agent checkout in a real browser, under policy, human-authenticated.

Usage:
  fondaco serve [--policy <file>]            Start the MCP server on stdio (one tool: checkout).
  fondaco spike <url> [--query <q>]          Live spike (SPE-198): drive a REAL merchant with your
            [--policy <file>] [--headful]    own browser profile + card; answers Q1. Needs you present.
  fondaco policy lint <file>                 Validate a policy file (.json / .yaml / .yml).
  fondaco vault import <prefs.json>          Encrypt shipping/contact prefs into ~/.fondaco.
  fondaco --help

Notes:
  - Policy + vault prefs are LOCAL config; agents never supply them over MCP.
  - The spike is the only step that uses a real card; it is never run automatically.`;

async function loadPolicyFile(path: string): Promise<ParsedPolicyDocument> {
  const raw = readFileSync(path, "utf8");
  let data: unknown;
  if (path.endsWith(".json")) {
    data = JSON.parse(raw);
  } else {
    try {
      const yaml = (await import("yaml")) as { parse(s: string): unknown };
      data = yaml.parse(raw);
    } catch {
      throw new Error(`cannot read ${path}: install the optional 'yaml' package (bun add yaml) or use a .json policy`);
    }
  }
  return parsePolicy(data, path);
}

function flag(args: string[], name: string): string | undefined {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : undefined;
}
function has(args: string[], name: string): boolean {
  return args.includes(`--${name}`);
}

async function loadConstraints(policyPath: string | undefined): Promise<CheckoutConstraints> {
  if (!policyPath) throw new Error("a policy is required: pass --policy <file>");
  const policy = await loadPolicyFile(policyPath);
  const prefs = new VaultStore().loadPrefs();
  if (!prefs) throw new Error("no vault prefs found — run `fondaco vault import <prefs.json>` first");
  return { policy: [policy], prefs };
}

export async function main(argv: string[]): Promise<number> {
  const [command, ...args] = argv;

  if (!command || command === "--help" || command === "-h" || command === "help") {
    console.log(HELP);
    return 0;
  }

  switch (command) {
    case "policy": {
      if (args[0] !== "lint" || !args[1]) {
        console.error("usage: fondaco policy lint <file>");
        return 2;
      }
      try {
        const doc = await loadPolicyFile(args[1]);
        console.log(`OK: ${args[1]} — default=${doc.default}, ${doc.rules.length} rule(s)`);
        return 0;
      } catch (err) {
        console.error(`INVALID: ${(err as Error).message}`);
        return 1;
      }
    }

    case "vault": {
      if (args[0] !== "import" || !args[1]) {
        console.error("usage: fondaco vault import <prefs.json>");
        return 2;
      }
      const prefs = JSON.parse(readFileSync(args[1], "utf8")) as VaultPrefs;
      const store = new VaultStore();
      store.savePrefs(prefs);
      console.log(`Sealed prefs into ${store.dir} (0600).`);
      return 0;
    }

    case "serve": {
      const constraints = await loadConstraints(flag(args, "policy"));
      const engine = new CheckoutEngine({
        driverFactory: async (allowlist) => {
          const { StagehandDriver } = await import("./driver/stagehand-driver.ts");
          const driver = new StagehandDriver({ allowlist });
          await driver.init();
          return driver;
        }
      });
      const { serveStdio } = await import("./mcp/server.ts");
      console.error("[fondaco] MCP server listening on stdio (tool: checkout)");
      await serveStdio({ engine, constraintsProvider: () => constraints });
      return 0;
    }

    case "spike": {
      const url = args[0];
      if (!url || url.startsWith("--")) {
        console.error("usage: fondaco spike <merchant-url> [--query <q>] [--policy <file>] [--headful]");
        return 2;
      }
      const constraints = await loadConstraints(flag(args, "policy"));
      const { runSpike } = await import("./spike.ts");
      const report = await runSpike({
        merchantUrl: url,
        query: flag(args, "query"),
        constraints,
        headless: false // always headful: the human must see the card and complete 3DS
      });
      // machine-readable report to stdout; human log went to stderr.
      console.log(JSON.stringify(report, null, 2));
      return report.result.status === "RECEIPT" ? 0 : 1;
    }

    default:
      console.error(`unknown command: ${command}\n\n${HELP}`);
      return 2;
  }
}

if (import.meta.main) {
  main(process.argv.slice(2))
    .then((code) => process.exit(code))
    .catch((err) => {
      console.error(`error: ${(err as Error).message}`);
      process.exit(1);
    });
}
