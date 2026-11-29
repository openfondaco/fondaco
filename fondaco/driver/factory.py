"""Engine selection + fallback. Default engine is jev-ultrafast (fast); if its
prerequisites aren't present (a CDP Chrome on cdp_url + TYPESAFE_API_KEY), the
factory transparently falls back to browser-use (which self-launches a browser).
Config-driven per-run selection is a later enhancement (SPE-222); for now this is
default=jev, fallback=browseruse.
"""
from __future__ import annotations

import os
import urllib.request
from typing import Awaitable, Callable, Optional

from .base import BaseBrowserDriver

DEFAULT_ENGINE = "jev"
FALLBACK_ENGINE = "browseruse"


class EngineUnavailable(RuntimeError):
    pass


def _jev_ready(cdp_url: str) -> None:
    """Raise EngineUnavailable unless jev can actually run: TypeSafe key + a CDP Chrome."""
    # Load .env so TYPESAFE_API_KEY etc. are visible even outside the shell env.
    try:
        from .jev_driver import _load_dotenv
        _load_dotenv()
    except Exception:
        pass
    if not os.environ.get("TYPESAFE_API_KEY"):
        raise EngineUnavailable("jev: TYPESAFE_API_KEY not set")
    try:
        urllib.request.urlopen(cdp_url.rstrip("/") + "/json/version", timeout=2).read()
    except Exception as e:
        raise EngineUnavailable(f"jev: no CDP browser at {cdp_url} ({e})")


async def build_driver(engine: str, allowlist: list[str], *, headless: bool = False, cdp_url: str = "http://localhost:9222", flow_cache: bool = True, flows_dir: Optional[str] = None) -> BaseBrowserDriver:
    if engine == "jev":
        _jev_ready(cdp_url)
        from .jev_driver import JevDriver
        d = JevDriver(allowlist, cdp_url=cdp_url, flow_cache=flow_cache, flows_dir=flows_dir)
        d.init()
        return d
    if engine == "browseruse":
        from .browseruse_driver import BrowserUseDriver
        d = BrowserUseDriver(allowlist, headless=headless)
        await d.init()
        return d
    raise ValueError(f"unknown engine: {engine}")


DriverFactory = Callable[[list[str], object], Awaitable[BaseBrowserDriver]]


def make_driver_factory(
    primary: str = DEFAULT_ENGINE,
    fallback: Optional[str] = FALLBACK_ENGINE,
    *,
    headless: bool = False,
    cdp_url: str = "http://localhost:9222",
    flow_cache: bool = True,
    flows_dir: Optional[str] = None,
    builder=build_driver,
    log: Optional[Callable[[str], None]] = None,
) -> DriverFactory:
    """A driver factory that uses `primary`, falling back to `fallback` if the
    primary engine is unavailable."""

    async def factory(allowlist: list[str], _target: object) -> BaseBrowserDriver:
        try:
            return await builder(primary, allowlist, headless=headless, cdp_url=cdp_url, flow_cache=flow_cache, flows_dir=flows_dir)
        except Exception as e:  # noqa: BLE001
            if fallback is None or fallback == primary:
                raise
            if log:
                log(f"[engine] primary '{primary}' unavailable ({e}); falling back to '{fallback}'")
            return await builder(fallback, allowlist, headless=headless, cdp_url=cdp_url, flow_cache=flow_cache, flows_dir=flows_dir)

    return factory
