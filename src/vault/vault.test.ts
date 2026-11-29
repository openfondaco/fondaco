import { describe, expect, test } from "bun:test";
import { mkdtempSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { generateKey, open, seal } from "./crypto.ts";
import { VaultStore } from "./store.ts";
import type { VaultPrefs } from "./prefs.ts";

const prefs: VaultPrefs = {
  shipping: { name: "Ada Lovelace", line1: "1 Analytical Way", city: "London", postal_code: "EC1A 1AA", country: "GB" },
  contact: { email: "ada@example.com", phone: "+44 20 7946 0000" },
  card: { id: "pm_saved_visa", brand: "visa", last4: "4242" }
};

describe("vault crypto (AES-256-GCM)", () => {
  test("seal → open round-trips", () => {
    const key = generateKey();
    const plaintext = Buffer.from("secret shipping prefs", "utf8");
    expect(open(key, seal(key, plaintext)).toString("utf8")).toBe("secret shipping prefs");
  });

  test("tampering with the blob fails authentication", () => {
    const key = generateKey();
    const blob = seal(key, Buffer.from("x"));
    blob.writeUInt8(blob.readUInt8(blob.length - 1) ^ 0xff, blob.length - 1); // flip a ciphertext byte
    expect(() => open(key, blob)).toThrow();
  });

  test("a wrong key fails to decrypt", () => {
    const blob = seal(generateKey(), Buffer.from("x"));
    expect(() => open(generateKey(), blob)).toThrow();
  });
});

describe("VaultStore", () => {
  test("persists and reloads prefs encrypted", () => {
    const dir = mkdtempSync(join(tmpdir(), "fondaco-vault-"));
    const store = new VaultStore({ dir });
    store.savePrefs(prefs);
    expect(new VaultStore({ dir }).loadPrefs()).toEqual(prefs);
  });

  test("keyfile and data are written 0600", () => {
    const dir = mkdtempSync(join(tmpdir(), "fondaco-vault-"));
    const store = new VaultStore({ dir });
    store.savePrefs(prefs);
    expect(statSync(join(dir, "key")).mode & 0o777).toBe(0o600);
    expect(statSync(join(dir, "prefs.enc")).mode & 0o777).toBe(0o600);
  });

  test("the data file on disk is not plaintext (no email leaks)", () => {
    const dir = mkdtempSync(join(tmpdir(), "fondaco-vault-"));
    const store = new VaultStore({ dir });
    store.savePrefs(prefs);
    const raw = require("node:fs").readFileSync(join(dir, "prefs.enc"));
    expect(raw.includes(Buffer.from("ada@example.com"))).toBe(false);
  });

  test("loadPrefs returns undefined when nothing saved", () => {
    const dir = mkdtempSync(join(tmpdir(), "fondaco-vault-"));
    expect(new VaultStore({ dir }).loadPrefs()).toBeUndefined();
  });

  test("a corrupt keyfile is rejected", () => {
    const dir = mkdtempSync(join(tmpdir(), "fondaco-vault-"));
    writeFileSync(join(dir, "key"), Buffer.from("too-short"));
    expect(() => new VaultStore({ dir }).getOrCreateKey()).toThrow(/corrupt vault keyfile/);
  });
});
