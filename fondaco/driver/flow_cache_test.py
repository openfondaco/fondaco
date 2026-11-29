from fondaco.driver.flow_cache import FlowCache, flow_signature, goal_key, match_action


def test_signature_stable_and_page_sensitive():
    a1 = [{"label": "Add to bag", "kind": "click"}, {"label": "Email", "kind": "fill"}]
    s1 = flow_signature("https://shop.test/products/x", a1, goal_key("add to cart"))
    assert s1 == flow_signature("https://shop.test/products/x?utm=1".replace("?utm=1", ""), a1, goal_key("add to cart"))
    # different page actions -> different signature
    a2 = a1 + [{"label": "Checkout", "kind": "click"}]
    assert flow_signature("https://shop.test/products/x", a2, goal_key("add to cart")) != s1
    # different goal -> different signature
    assert flow_signature("https://shop.test/products/x", a1, goal_key("other goal")) != s1


def test_match_action_by_label_and_kind():
    actions = [{"id": "e1", "label": "Add to bag", "kind": "click"}, {"id": "e2", "label": "Email", "kind": "fill"}]
    assert match_action(actions, {"label": "add to bag", "kind": "click"})["id"] == "e1"
    assert match_action(actions, {"label": "Add to bag", "kind": "fill"}) is None   # kind mismatch
    assert match_action(actions, {"label": "Nope"}) is None


def test_cache_roundtrip_persists(tmp_path):
    c = FlowCache(str(tmp_path), enabled=True)
    c.put("shop.test", "sig1", {"operation": "CLICK", "label": "Add to bag", "kind": "click"})
    assert c.get("shop.test", "sig1")["label"] == "Add to bag"
    # a fresh instance reads it from disk
    assert FlowCache(str(tmp_path)).get("shop.test", "sig1")["operation"] == "CLICK"


def test_disabled_cache_is_noop(tmp_path):
    c = FlowCache(str(tmp_path), enabled=False)
    c.put("shop.test", "sig1", {"operation": "CLICK", "label": "x"})
    assert c.get("shop.test", "sig1") is None
    assert not (tmp_path / "shop.test.json").exists()
