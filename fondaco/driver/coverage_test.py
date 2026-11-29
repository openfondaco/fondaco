from fondaco.driver.coverage import (
    DomProbe, classify, classify_failure_mode, summarize,
    OUTCOME_REACHED, OUTCOME_STALLED, OUTCOME_DENIED, OUTCOME_ERROR,
    FM_HIDDEN_ADD_TO_CART, FM_NO_ADD_TO_CART, FM_SIZE_PICKER,
    FM_NAV_BLOCKED, FM_TOTAL_UNREADABLE, FM_UNSUPPORTED_STACK, FM_STALLED_ON_PRODUCT,
)


def test_product_page_stall_overrides_engine_reason():
    # ended on a /products/ URL -> add-to-cart never completed, even though the
    # engine said "unsupported_stack" (it mistook the PDP price for a total).
    probe = DomProbe(url="https://shop.test/products/x", payment_signal=False)
    assert classify_failure_mode("unsupported_stack", probe) == FM_STALLED_ON_PRODUCT


def test_real_checkout_url_keeps_unsupported_stack():
    probe = DomProbe(url="https://shop.test/checkouts/cn/abc", payment_signal=True)
    assert classify_failure_mode("unsupported_stack", probe) == FM_UNSUPPORTED_STACK


def test_needs_approval_is_reached():
    r = classify("shop.test", "NEEDS_APPROVAL", "payment_authentication", DomProbe(url="https://shop.test/checkout"))
    assert r.outcome == OUTCOME_REACHED and r.failure_mode is None


def test_denied_is_denied():
    r = classify("shop.test", "DENIED", "amount_over_cap", DomProbe())
    assert r.outcome == OUTCOME_DENIED


def test_failed_is_error():
    r = classify("shop.test", "FAILED", "session_lost", DomProbe())
    assert r.outcome == OUTCOME_ERROR


def test_thrown_error_is_error():
    r = classify("shop.test", "", "", DomProbe(), error="Timeout")
    assert r.outcome == OUTCOME_ERROR and r.error == "Timeout"


def test_hidden_add_to_cart_mode():
    # the Allbirds case: button in DOM but none visible.
    probe = DomProbe(url="https://allbirds.test/products/x", add_to_cart_total=3, add_to_cart_visible=0)
    r = classify("allbirds.test", "NEEDS_MANUAL", "unsupported_stack", probe)
    assert r.outcome == OUTCOME_STALLED and r.failure_mode == FM_HIDDEN_ADD_TO_CART


def test_size_picker_mode():
    probe = DomProbe(add_to_cart_total=0, add_to_cart_visible=0, has_unselected_variant=True)
    assert classify_failure_mode("unsupported_stack", probe) == FM_SIZE_PICKER


def test_nav_blocked_wins_over_dom():
    probe = DomProbe(add_to_cart_total=2, add_to_cart_visible=0)
    assert classify_failure_mode("navigation_blocked off allowlist", probe) == FM_NAV_BLOCKED


def test_total_unreadable_at_checkout():
    probe = DomProbe(payment_signal=True)
    assert classify_failure_mode("total_unreadable", probe) == FM_TOTAL_UNREADABLE


def test_unsupported_stack_at_payment():
    probe = DomProbe(payment_signal=True)
    assert classify_failure_mode("unsupported_stack: no native method", probe) == FM_UNSUPPORTED_STACK


def test_no_add_to_cart_when_none_present():
    probe = DomProbe(add_to_cart_total=0, add_to_cart_visible=0)
    assert classify_failure_mode("stalled", probe) == FM_NO_ADD_TO_CART


def test_summarize_completion_rate_and_ranking():
    recs = [
        classify("a", "NEEDS_APPROVAL", "", DomProbe()),
        classify("b", "NEEDS_APPROVAL", "", DomProbe()),
        classify("c", "NEEDS_MANUAL", "unsupported_stack", DomProbe(add_to_cart_total=1, add_to_cart_visible=0)),
        classify("d", "NEEDS_MANUAL", "unsupported_stack", DomProbe(add_to_cart_total=2, add_to_cart_visible=0)),
        classify("e", "DENIED", "cap", DomProbe()),
    ]
    s = summarize(recs)
    assert s["n"] == 5 and s["reached"] == 2 and s["completion_rate"] == 0.4
    assert s["by_outcome"][OUTCOME_REACHED] == 2
    # hidden-add-to-cart is the most common failure mode (2 of them)
    assert list(s["by_failure_mode"].items())[0] == (FM_HIDDEN_ADD_TO_CART, 2)
