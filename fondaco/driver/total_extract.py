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
  const money = /([$£€¥])\s?(\d[\d.,]*)|(\d[\d.,]*)\s?(USD|GBP|EUR|JPY|CAD|AUD)/i;
  const prio = [[/grand total/i,5],[/order total/i,4],[/total due|amount due|amount to pay|you pay|to pay/i,4],[/\btotal\b/i,3]];
  const text = (document.body && document.body.innerText) || '';
  const lines = text.split('\n').map(l => l.trim());
  let best = null;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].length > 120) continue;
    const mm = lines[i].match(money);
    if (!mm) continue;
    // Skip promo / threshold / savings lines that mention money + "total"-ish words.
    const promo = /free shipping|unlock|away|spend|you saved|save|remaining|to go|earn|reward|gift card|threshold|discount|off\b/i;
    let score = 0, label = '';
    for (let j = Math.max(0, i - 2); j <= i; j++) {
      if (/\bsubtotal\b/i.test(lines[j])) { score = -100; break; }   // this amount is a subtotal; skip
      if (promo.test(lines[j])) { score = -100; break; }
      for (const [re, s] of prio) if (re.test(lines[j]) && s > score) { score = s; label = lines[j]; }
    }
    if (score < 3) continue;
    if (!best || score >= best.score) best = { score, label: (label + ' | ' + lines[i]).trim(), amount: mm[0], currency: mm[1] || mm[4] || '' };
  }
  return best;
})()
"""
