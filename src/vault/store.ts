// The encrypted local vault store. Holds shipping/contact prefs + the non-secret
// card reference, sealed with AES-256-GCM. Key material is a 0600 keyfile and
// the data is a 0600 blob, both under a dir that defaults to ~/.fondaco. No
// hosted service, no OS keychain (CONTEXT decision 5).
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { generateKey, open, seal, VAULT_KEY_BYTES } from "./crypto.ts";
import type { VaultPrefs } from "./prefs.ts";

const OWNER_ONLY = 0o600;
const OWNER_ONLY_DIR = 0o700;

export interface VaultStoreOptions {
  /** defaults to ~/.fondaco */
  dir?: string;
}

export class VaultStore {
  readonly dir: string;
  private readonly keyPath: string;
  private readonly dataPath: string;

  constructor(opts: VaultStoreOptions = {}) {
    this.dir = opts.dir ?? join(homedir(), ".fondaco");
    this.keyPath = join(this.dir, "key");
    this.dataPath = join(this.dir, "prefs.enc");
  }

  private ensureDir(): void {
    if (!existsSync(this.dir)) mkdirSync(this.dir, { recursive: true, mode: OWNER_ONLY_DIR });
  }

  /** Read the keyfile, or mint one on first use. Always written mode 0600. */
  getOrCreateKey(): Buffer {
    this.ensureDir();
    if (existsSync(this.keyPath)) {
      const key = readFileSync(this.keyPath);
      if (key.length !== VAULT_KEY_BYTES) throw new Error(`corrupt vault keyfile at ${this.keyPath}`);
      return key;
    }
    const key = generateKey();
    writeFileSync(this.keyPath, key, { mode: OWNER_ONLY });
    chmodSync(this.keyPath, OWNER_ONLY);
    return key;
  }

  savePrefs(prefs: VaultPrefs): void {
    this.ensureDir();
    const key = this.getOrCreateKey();
    const blob = seal(key, Buffer.from(JSON.stringify(prefs), "utf8"));
    writeFileSync(this.dataPath, blob, { mode: OWNER_ONLY });
    chmodSync(this.dataPath, OWNER_ONLY);
  }

  loadPrefs(): VaultPrefs | undefined {
    if (!existsSync(this.dataPath)) return undefined;
    const key = this.getOrCreateKey();
    const plaintext = open(key, readFileSync(this.dataPath));
    return JSON.parse(plaintext.toString("utf8")) as VaultPrefs;
  }
}
