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
# or null. Scans text lines containing a money amount + a total-ish label, scoring
# by label priority and preferring the last/highest match (totals sit at the end).
TOTAL_JS = r"""
(() => {
  const money = /([$£€¥])\s?(\d[\d.,]*)|(\d[\d.,]*)\s?(USD|GBP|EUR|JPY|CAD|AUD)/i;
  const prio = [[/grand total/i,5],[/order total/i,4],[/total due|amount due|amount to pay|you pay|to pay/i,4],[/\btotal\b/i,3],[/\bsubtotal\b/i,1]];
  const text = (document.body && document.body.innerText) || '';
  const lines = text.split('\n').map(l => l.trim()).filter(Boolean);
  let best = null;
  for (const line of lines) {
    if (line.length > 120) continue;
    const mm = line.match(money);
    if (!mm) continue;
    let score = 0;
    for (const [re, s] of prio) if (re.test(line)) score = Math.max(score, s);
    // 'subtotal' alone must not win over a real total
    if (/\bsubtotal\b/i.test(line) && !/grand total|order total/i.test(line)) score = Math.min(score, 1);
    if (score < 3) continue;
    if (!best || score >= best.score) best = { score, label: line, amount: mm[0], currency: mm[1] || mm[4] || '' };
  }
  return best;
})()
"""
