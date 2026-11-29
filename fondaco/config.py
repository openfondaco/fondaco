"""Fondaco config file (SPE-222/223). A single place to set the browser engine +
fallback, the final-total gate, the default profile/card, and the policy path.
Loaded from (first found): --config PATH, ./fondaco.toml, ./fondaco.config.json,
~/.fondaco/config.toml, ~/.fondaco/config.json. CLI flags override the file.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Optional


@dataclass
class Config:
    engine: str = "jev"
    fallback: Optional[str] = "browseruse"
    cdp_url: str = "http://localhost:9222"
    gate_on_final_total: bool = True
    flow_cache: bool = True          # replay learned merchant navigation (SPE-215)
    flows_dir: Optional[str] = None  # where learned flows are stored (default ~/.fondaco/flows)
    profile: Optional[str] = None
    card: Optional[str] = None
    policy: Optional[str] = None


_DEFAULT_PATHS = [
    "fondaco.toml",
    "fondaco.config.json",
    str(Path.home() / ".fondaco" / "config.toml"),
    str(Path.home() / ".fondaco" / "config.json"),
]


def _read(path: str) -> dict:
    text = Path(path).read_text()
    if path.endswith(".toml"):
        import tomllib  # stdlib (3.11+)
        return tomllib.loads(text)
    return json.loads(text)


def find_config_path(explicit: Optional[str] = None) -> Optional[str]:
    if explicit:
        return explicit
    for p in _DEFAULT_PATHS:
        if Path(p).exists():
            return p
    return None


def load_config(path: Optional[str] = None) -> Config:
    """Load config from the given/first-found file, ignoring unknown keys. Returns
    defaults when no file exists."""
    chosen = find_config_path(path)
    if not chosen:
        return Config()
    raw = _read(chosen)
    known = {f.name for f in fields(Config)}
    return Config(**{k: v for k, v in raw.items() if k in known})
