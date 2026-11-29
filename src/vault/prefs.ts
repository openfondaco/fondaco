// Vault prefs: the shipping + contact data the Driver fills into checkout forms
// (flow step 4), plus a NON-SECRET reference to a native saved card (flow step
// 5). There is deliberately no PAN/CVV here — the raw card lives only in the
// browser's own saved-payment store / Apple Pay / Link, which we drive by
// clicking, never by typing. Fondaco never holds a PAN.

export interface ShippingPrefs {
  name: string;
  line1: string;
  line2?: string;
  city: string;
  postal_code: string;
  country: string;
  state?: string;
}

export interface ContactPrefs {
  email: string;
  phone?: string;
}

/** Enough to pick the right native saved method — NO pan, NO cvv. */
export interface CardRef {
  id: string;
  brand: string;
  last4: string;
  label?: string;
}

export interface VaultPrefs {
  shipping: ShippingPrefs;
  contact: ContactPrefs;
  card?: CardRef;
}

/**
 * Resolve a driver-supplied prefKey ("shipping.line1", "contact.email") to a
 * value, or undefined when the vault has no entry. The Driver NEVER invents
 * data; a required field with no pref pauses the flow to the human.
 */
export function resolvePref(prefs: VaultPrefs, prefKey: string): string | undefined {
  const [group, field] = prefKey.split(".");
  if (group === "shipping" && field) {
    const value = (prefs.shipping as unknown as Record<string, unknown>)[field];
    return typeof value === "string" ? value : undefined;
  }
  if (group === "contact" && field) {
    const value = (prefs.contact as unknown as Record<string, unknown>)[field];
    return typeof value === "string" ? value : undefined;
  }
  return undefined;
}
