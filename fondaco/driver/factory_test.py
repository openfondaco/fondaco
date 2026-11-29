import pytest

from fondaco.driver.factory import DEFAULT_ENGINE, FALLBACK_ENGINE, make_driver_factory


async def test_default_is_jev_fallback_browseruse():
    assert DEFAULT_ENGINE == "jev"
    assert FALLBACK_ENGINE == "browseruse"


async def test_uses_primary_when_available():
    built = []

    async def fake_builder(engine, allowlist, **kw):
        built.append(engine)
        return object()

    factory = make_driver_factory("jev", "browseruse", builder=fake_builder)
    await factory(["x"], None)
    assert built == ["jev"]


async def test_falls_back_when_primary_unavailable():
    built = []

    async def fake_builder(engine, allowlist, **kw):
        built.append(engine)
        if engine == "jev":
            raise RuntimeError("jev: no CDP browser")
        return object()

    logs = []
    factory = make_driver_factory("jev", "browseruse", builder=fake_builder, log=logs.append)
    await factory(["x"], None)
    assert built == ["jev", "browseruse"]
    assert any("falling back" in m for m in logs)


async def test_no_fallback_reraises():
    async def fake_builder(engine, allowlist, **kw):
        raise RuntimeError("boom")

    factory = make_driver_factory("jev", None, builder=fake_builder)
    with pytest.raises(RuntimeError, match="boom"):
        await factory(["x"], None)
