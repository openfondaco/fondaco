"""Deterministic order-total extraction for the policy amount gate (SPE-221).

The amount cap is a model-proof spend limit, so the total must NOT come from an
LLM reading a number. We read it from the DOM (TOTAL_JS, run via the engine's
evaluate) and parse it with a currency-aware, locale-tolerant parser. If we can't
read it confidently, the caller returns NEEDS_MANUAL rather than gating on a guess.
"""
from __future__ import annotations

import re
from typing import Optional

_SYMBOL_TO_CODE = {"$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY"}


def detect_currency(text: str) -> Optional[str]:
    for sym, code in _SYMBOL_TO_CODE.items():
        if sym in text:
            return code
    m = re.search(r"\b(USD|GBP|EUR|JPY|CAD|AUD)\b", text, re.IGNORECASE)
    return m.group(1).upper() if m else None


def parse_money_to_minor(s: str) -> Optional[int]:
    """Parse a money string to integer minor units. Handles $1,234.56 / 1.234,56 /
    £5.00 / 17,42 € / plain 1742.00. Returns None if no number is found."""
    if not s:
        return None
    m = re.search(r"[-+]?\d[\d.,\s ]*\d|\d", s)
    if not m:
        return None
    num = re.sub(r"[\s ]", "", m.group(0))
    if "," in num and "." in num:
        # the right-most separator is the decimal point
        if num.rfind(",") > num.rfind("."):
            num = num.replace(".", "").replace(",", ".")
        else:
            num = num.replace(",", "")
    elif "," in num:
        # comma only: decimal if it leads the last 1-2 digits, else thousands
        if re.search(r",\d{1,2}$", num):
            num = num.replace(",", ".")
        else:
            num = num.replace(",", "")
    # else only '.' or plain digits
    try:
        return round(float(num) * 100)
    except ValueError:
        return None


# Runs in the checkout page; returns {amount, currency, label} for the grand total,
# or null. Shopify et al. render the label ("Total") and the amount ("$87.45") in
# SEPARATE lines/cells, so we pair each money amount with the best total-ish label
# within the preceding 2 lines (and allow same-line). Subtotal is scored low so it
# never beats the real total; among equal scores the LAST wins (totals sit at the end).
TOTAL_JS = r"""
(() => {
  const money = /([$£€¥])\s?\d[\d.,]*|\d[\d.,]*\s?(USD|GBP|EUR|JPY|CAD|AUD)/i;
  const promo = /free shipping|unlock|away|spend|you saved|save|remaining|to go|earn|reward|gift card|threshold|discount|off\b|estimated/i;
  const out = [];
  let order = 0;
  for (const el of document.querySelectorAll('*')) {
    if (el.children.length > 0) continue;                 // leaf elements only
    const t = (el.textContent || '').trim();
    if (t.length > 40) continue;
    const mm = t.match(money);
    if (!mm) continue;
    // Climb ancestors to find a total-labelled row/container around this amount.
    let node = el, score = 0, label = '';
    for (let up = 0; up < 5 && node; up++, node = node.parentElement) {
      const row = (node.textContent || '').trim();
      if (row.length > 220) break;
      if (promo.test(row)) { score = -100; break; }
      if (/\bsubtotal\b/i.test(row) && !/grand total|order total/i.test(row)) { score = -100; break; }
      if (/grand total/i.test(row)) { score = 5; label = row; break; }
      if (/order total|total due|amount due|\btotal\b/i.test(row)) { if (score < 3) { score = 3; label = row; } }
    }
    if (score >= 3) out.push({ score, amount: mm[0], label: label.slice(0, 60), order: order++ });
  }
  // Highest score wins; among ties, the last in document order (totals sit at the end).
  out.sort((a, b) => a.score - b.score || a.order - b.order);
  const best = out[out.length - 1];
  return best ? { amount: best.amount, currency: (best.amount.match(/[$£€¥]/) || [''])[0], label: best.label, score: best.score } : null;
})()
"""
