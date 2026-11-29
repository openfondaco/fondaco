// AES-256-GCM sealing for the local vault (CONTEXT decision 5). Dependency-free
// (node:crypto). The key lives in a 0600 keyfile under ~/.fondaco — NOT the OS
// keychain, so Fondaco works in headless/non-login sessions (Hermes/OpenClaw).
// This is a password-manager posture for your OWN card prefs, not PCI custody:
// there is no PAN here anyway (see prefs.ts).
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";

export const VAULT_KEY_BYTES = 32;
const IV_BYTES = 12;
const TAG_BYTES = 16;
const FORMAT_VERSION = 1;

export function generateKey(): Buffer {
  return randomBytes(VAULT_KEY_BYTES);
}

/** Seal plaintext → self-describing blob: [version][iv(12)][tag(16)][ciphertext]. */
export function seal(key: Buffer, plaintext: Buffer): Buffer {
  assertKey(key);
  const iv = randomBytes(IV_BYTES);
  const cipher = createCipheriv("aes-256-gcm", key, iv);
  const ciphertext = Buffer.concat([cipher.update(plaintext), cipher.final()]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([Buffer.from([FORMAT_VERSION]), iv, tag, ciphertext]);
}

export function open(key: Buffer, blob: Buffer): Buffer {
  assertKey(key);
  if (blob.length < 1 + IV_BYTES + TAG_BYTES) throw new Error("vault blob is truncated");
  if (blob[0] !== FORMAT_VERSION) throw new Error(`unsupported vault format version ${blob[0]}`);
  const iv = blob.subarray(1, 1 + IV_BYTES);
  const tag = blob.subarray(1 + IV_BYTES, 1 + IV_BYTES + TAG_BYTES);
  const ciphertext = blob.subarray(1 + IV_BYTES + TAG_BYTES);
  const decipher = createDecipheriv("aes-256-gcm", key, iv);
  decipher.setAuthTag(tag);
  // GCM auth failure throws here — tamper detection is the point.
  return Buffer.concat([decipher.update(ciphertext), decipher.final()]);
}

function assertKey(key: Buffer): void {
  if (key.length !== VAULT_KEY_BYTES) throw new Error(`vault key must be ${VAULT_KEY_BYTES} bytes`);
}
