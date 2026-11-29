import json

from fondaco.config import Config, load_config


def test_defaults_when_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    c = load_config()
    assert c.engine == "jev" and c.fallback == "browseruse" and c.gate_on_final_total is True


def test_loads_toml(tmp_path):
    p = tmp_path / "fondaco.toml"
    p.write_text('engine = "browseruse"\ngate_on_final_total = false\nprofile = "ada"\n')
    c = load_config(str(p))
    assert c.engine == "browseruse" and c.gate_on_final_total is False and c.profile == "ada"
    assert c.fallback == "browseruse"  # untouched default


def test_loads_json_and_ignores_unknown_keys(tmp_path):
    p = tmp_path / "fondaco.config.json"
    p.write_text(json.dumps({"engine": "jev", "card": "amex", "bogus": 1}))
    c = load_config(str(p))
    assert c.engine == "jev" and c.card == "amex"


def test_default_path_discovery(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fondaco.toml").write_text('cdp_url = "http://localhost:9333"\n')
    assert load_config().cdp_url == "http://localhost:9333"
