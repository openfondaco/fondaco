#!/usr/bin/env bun
// `bun run spike -- <merchant-url> [--query <q>] --policy <file>`
// Thin wrapper around the `fondaco spike` CLI command (SC8). The real work is in
// src/spike.ts; this exists so `npm run spike` / `bun run spike` just works.
import { main } from "../src/cli.ts";

const code = await main(["spike", ...process.argv.slice(2)]);
process.exit(code);
