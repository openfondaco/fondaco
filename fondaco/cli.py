"""The `fondaco` CLI. Self-hosted: everything runs on the user's machine.

  fondaco serve [--policy FILE]            start the MCP server (stdio)
  fondaco spike URL [--query Q] [--policy FILE] [--headful]   live checkout spike
  fondaco policy lint FILE                 validate a policy file (JSON or YAML)
  fondaco vault import PREFS.json          seal shipping/contact prefs into the vault
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
from pathlib import Path

from .checkout.contract import CheckoutConstraints
from .policy.parse import ParsedPolicyDocument, parse_policy
from .vault.prefs import prefs_from_dict
from .vault.store import VaultStore


def _load_policy_file(path: str) -> ParsedPolicyDocument:
    raw = Path(path).read_text()
    if path.endswith(".json"):
        data = json.loads(raw)
    else:
        try:
            import yaml  # optional
        except ImportError as e:
            raise SystemExit(f"cannot read {path}: install PyYAML (pip install pyyaml) or use a .json policy") from e
        data = yaml.safe_load(raw)
    return parse_policy(data, path)


def _load_constraints(policy_path: str | None, gate_on_final_total: bool = True, profile_id: str | None = None, card_id: str | None = None) -> CheckoutConstraints:
    if not policy_path:
        raise SystemExit("a policy is required: pass --policy FILE")
    policy = _load_policy_file(policy_path)
    store = VaultStore()
    if profile_id:
        from .vault.profile import profile_to_prefs
        profile = store.load_profile(profile_id)
        if profile is None:
            raise SystemExit(f"no profile '{profile_id}' — run `fondaco profile import PROFILE.json` first")
        prefs = profile_to_prefs(profile, card_id)
    else:
        prefs = store.load_prefs()
        if prefs is None:
            raise SystemExit("no vault prefs — run `fondaco profile import PROFILE.json` (or `fondaco vault import PREFS.json`) first")
    return CheckoutConstraints(policy=[policy], prefs=prefs, gate_on_final_total=gate_on_final_total)


def _build_engine(engine: str = "jev"):
    import sys

    from .checkout.engine import CheckoutEngine
    from .driver.factory import FALLBACK_ENGINE, make_driver_factory

    factory = make_driver_factory(
        primary=engine,
        fallback=FALLBACK_ENGINE if engine != FALLBACK_ENGINE else None,
        headless=False,
        log=lambda m: print(m, file=sys.stderr),
    )
    return CheckoutEngine(factory)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fondaco", description="Agent checkout in a real browser, under policy, human-authenticated.")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="start the MCP server on stdio")
    p_serve.add_argument("--policy")
    p_serve.add_argument("--engine", choices=["jev", "browseruse"], default="jev", help="browser engine (default: jev, falls back to browseruse)")
    p_serve.add_argument("--no-final-total", dest="final_total", action="store_false", default=True, help="gate on the current checkout total instead of advancing for the final (post-shipping) total")
    p_serve.add_argument("--profile", help="use a stored profile id for shipping/contact/card")
    p_serve.add_argument("--card", help="which of the profile's cards to use (card id)")

    p_spike = sub.add_parser("spike", help="live checkout spike on a real merchant")
    p_spike.add_argument("url")
    p_spike.add_argument("--query")
    p_spike.add_argument("--policy")
    p_spike.add_argument("--engine", choices=["jev", "browseruse"], default="jev")
    p_spike.add_argument("--no-final-total", dest="final_total", action="store_false", default=True)
    p_spike.add_argument("--profile", help="use a stored profile id")
    p_spike.add_argument("--card", help="which profile card to use (card id)")
    p_spike.add_argument("--headful", action="store_true", default=True)

    p_policy = sub.add_parser("policy", help="policy tools")
    p_policy.add_argument("action", choices=["lint"])
    p_policy.add_argument("file")

    p_vault = sub.add_parser("vault", help="vault tools")
    p_vault.add_argument("action", choices=["import"])
    p_vault.add_argument("file")

    p_profile = sub.add_parser("profile", help="profile tools (person: shipping/billing + email + cards)")
    p_profile.add_argument("action", choices=["import", "list"])
    p_profile.add_argument("file", nargs="?")

    args = parser.parse_args(argv)

    if args.command == "policy":
        try:
            doc = _load_policy_file(args.file)
        except Exception as e:  # noqa: BLE001
            print(f"INVALID: {e}", file=sys.stderr)
            return 1
        print(f"OK: {args.file} — default={doc.default}, {len(doc.rules)} rule(s)")
        return 0

    if args.command == "vault":
        prefs = prefs_from_dict(json.loads(Path(args.file).read_text()))
        store = VaultStore()
        store.save_prefs(prefs)
        print(f"Sealed prefs into {store.dir} (0600).")
        return 0

    if args.command == "profile":
        from .vault.profile import profile_from_dict

        store = VaultStore()
        if args.action == "list":
            for pid in store.list_profiles():
                print(pid)
            return 0
        if not args.file:
            print("usage: fondaco profile import PROFILE.json", file=sys.stderr)
            return 2
        profile = profile_from_dict(json.loads(Path(args.file).read_text()))
        store.save_profile(profile)
        print(f"Sealed profile '{profile.id}' ({len(profile.cards)} card(s)) into {store.dir} (0600).")
        return 0

    if args.command == "serve":
        from .mcp.server import serve_stdio

        constraints = _load_constraints(args.policy, gate_on_final_total=args.final_total, profile_id=args.profile, card_id=args.card)
        engine = _build_engine(args.engine)
        print(f"[fondaco] MCP server listening on stdio (tool: checkout, engine: {args.engine})", file=sys.stderr)
        asyncio.run(serve_stdio(engine, lambda: constraints))
        return 0

    if args.command == "spike":
        from .spike import run_spike

        constraints = _load_constraints(args.policy, gate_on_final_total=args.final_total, profile_id=args.profile, card_id=args.card)
        report = asyncio.run(run_spike(args.url, constraints, query=args.query, headless=False, engine_name=args.engine))
        print(json.dumps(_to_jsonable(report), indent=2))
        return 0 if report.result.status == "RECEIPT" else 1

    parser.print_help()
    return 0


def _to_jsonable(obj):
    if dataclasses.is_dataclass(obj):
        return {k: _to_jsonable(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, list):
        return [_to_jsonable(v) for v in obj]
    return obj


if __name__ == "__main__":
    raise SystemExit(main())
