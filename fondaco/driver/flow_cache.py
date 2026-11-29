"""Record-and-replay cache for learned merchant navigation (SPE-215).

The jev drive loop is observe -> model.choose (a paid LLM call) -> act, repeated
per step. Once a merchant's flow succeeds, we can REPLAY the same clicks without
re-reasoning: key each step by (domain, page-signature) and remember the action
taken. On a later run, a cache hit skips model.choose; a miss falls back to the
model and re-learns. Generic (learned, not hardcoded per merchant).

Guardrails: the cache only replaces navigation *choices*. Every replayed step
still passes the nav-allowlist + no-PAN guards and the policy gate; settlement is
never cached (always confirmed live); the human handoff is untouched.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit


def flow_signature(url: str, actions: list[dict], goal_key: str = "") -> str:
    """Stable key for a page state: url path + a hash of the interactive-element
    labels (+ a short goal tag). Same page + same goal -> same signature."""
    path = urlsplit(url if url.startswith("http") else f"https://{url}").path or "/"
    labels = sorted((str(a.get("label") or "")[:40]) for a in actions if a.get("kind") in ("click", "fill", "select"))
    h = hashlib.sha256(("|".join(labels)).encode()).hexdigest()[:12]
    return f"{goal_key}:{path}#{h}"


def match_action(actions: list[dict], step: dict) -> Optional[dict]:
    """Find the live action matching a cached step by label (+ kind)."""
    label = (step.get("label") or "").strip().lower()
    kind = step.get("kind")
    if not label:
        return None
    for a in actions:
        if (str(a.get("label") or "").strip().lower() == label) and (kind is None or a.get("kind") == kind):
            return a
    return None


def goal_key(goal: str) -> str:
    return hashlib.sha256(goal.encode()).hexdigest()[:8]


class FlowCache:
    """Per-domain cache of page-signature -> step {operation, label, kind}. Persisted
    as plain JSON (no secrets — just action labels/urls) under a flows dir."""

    def __init__(self, dir: Optional[str] = None, enabled: bool = True) -> None:
        self.dir = Path(dir) if dir else Path.home() / ".fondaco" / "flows"
        self.enabled = enabled
        self._mem: dict[str, dict] = {}

    def _path(self, domain: str) -> Path:
        safe = domain.replace("/", "_")
        return self.dir / f"{safe}.json"

    def _load(self, domain: str) -> dict:
        if domain in self._mem:
            return self._mem[domain]
        p = self._path(domain)
        data = {}
        if p.exists():
            try:
                data = json.loads(p.read_text())
            except Exception:
                data = {}
        self._mem[domain] = data
        return data

    def get(self, domain: str, sig: str) -> Optional[dict]:
        if not self.enabled:
            return None
        return self._load(domain).get(sig)

    def put(self, domain: str, sig: str, step: dict) -> None:
        if not self.enabled:
            return
        data = self._load(domain)
        data[sig] = step
        self.dir.mkdir(parents=True, exist_ok=True)
        self._path(domain).write_text(json.dumps(data, indent=0))
