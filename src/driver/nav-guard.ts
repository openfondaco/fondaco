// Choke point #1 (SPE-201 / SC3a): every navigation is checked against the
// policy merchant_domain allowlist IN CODE, before the browser loads anything.
// The model is never trusted to "decide" whether a domain is allowed.
import { domainMatches } from "../policy/glob.ts";
import { normalizeMerchantDomain } from "../policy/normalize.ts";

export class NavigationBlockedError extends Error {
  readonly url: string;
  readonly domain: string;
  constructor(url: string, domain: string, allowlist: string[]) {
    super(
      `navigation to ${domain} blocked: not on the policy merchant_domain allowlist [${allowlist.join(", ") || "<empty>"}]`
    );
    this.name = "NavigationBlockedError";
    this.url = url;
    this.domain = domain;
  }
}

/**
 * Extract the host from a URL, defaulting a scheme-less value to https.
 * Rejects non-http(s) schemes outright (data:, file:, javascript:, chrome:…).
 */
export function hostOf(url: string): string {
  const trimmed = url.trim();
  // A leading scheme token (with or without "//"): reject anything that isn't
  // http(s) before it can reach the browser — data:, file:, javascript:, chrome:…
  const schemeMatch = /^([a-z][a-z0-9+.-]*):/i.exec(trimmed);
  if (schemeMatch) {
    const scheme = schemeMatch[1]!.toLowerCase();
    if (scheme !== "http" && scheme !== "https") {
      throw new Error(`refusing non-http(s) navigation scheme: ${scheme}:`);
    }
  }
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  let parsed: URL;
  try {
    parsed = new URL(withScheme);
  } catch {
    throw new Error(`invalid navigation URL: ${url}`);
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    throw new Error(`refusing non-http(s) navigation scheme: ${parsed.protocol}`);
  }
  return normalizeMerchantDomain(parsed.hostname);
}

/**
 * Default-deny: an empty allowlist blocks everything. Returns the normalized
 * host when allowed; throws NavigationBlockedError otherwise.
 */
export function assertNavigationAllowed(url: string, allowlist: string[]): string {
  const domain = hostOf(url);
  const allowed = allowlist.some((pattern) => domainMatches(pattern, domain));
  if (!allowed) throw new NavigationBlockedError(url, domain, allowlist);
  return domain;
}
