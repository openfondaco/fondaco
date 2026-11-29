import pytest

from fondaco.driver.payment_extract import classify_payment_label, methods_from_actions, normalize_methods


def test_normalize_dedupes_and_drops_raw_when_wallet_present():
    merged = normalize_methods([
        {"kind": "shop-pay", "label": "Shop Pay"},
        {"kind": "raw-pan-form", "label": "Card number"},
        {"kind": "shop-pay", "label": "Shop Pay (dup)"},
        {"kind": "paypal", "label": "PayPal"},
    ])
    kinds = {m["kind"] for m in merged}
    assert kinds == {"shop-pay", "paypal"}  # dedup + raw dropped


def test_normalize_keeps_raw_when_only_card():
    assert normalize_methods([{"kind": "raw-pan-form", "label": "Card number"}]) == [{"kind": "raw-pan-form", "label": "Card number"}]


@pytest.mark.parametrize("text,kind", [
    ("Apple Pay", "apple-pay"),
    ("Shop Pay", "shop-pay"),
    ("Pay with Google Pay", "google-pay"),
    ("PayPal", "paypal"),
    ("Pay with Link", "link"),
    ("Visa ending in 4242", "saved-card"),
    ("Card number", "raw-pan-form"),
    ("Email", None),
    ("Continue to shipping", None),
])
def test_classify_payment_label(text, kind):
    assert classify_payment_label(text) == kind


def test_wallets_detected_alongside_card_form():
    actions = [
        {"label": "Shop Pay", "role": "button", "kind": "click"},
        {"label": "PayPal", "role": "button", "kind": "click"},
        {"label": "Card number", "role": "textbox", "kind": "fill"},
        {"label": "Email", "role": "textbox", "kind": "fill"},
    ]
    kinds = {m["kind"] for m in methods_from_actions(actions)}
    # wallets present -> raw-pan-form dropped; never "unsupported_stack"
    assert "shop-pay" in kinds and "paypal" in kinds
    assert "raw-pan-form" not in kinds


def test_raw_pan_only_when_no_wallet():
    actions = [{"label": "Card number", "role": "textbox", "kind": "fill"}]
    assert methods_from_actions(actions) == [{"kind": "raw-pan-form", "label": "Card number"}]


def test_dedupes_by_kind():
    actions = [{"label": "Shop Pay"}, {"label": "Shop Pay button"}]
    assert [m["kind"] for m in methods_from_actions(actions)] == ["shop-pay"]
