from fondaco.checkout.engine import _select_payment
from fondaco.driver.base import PaymentMethod
from fondaco.vault.prefs import CardRef


def methods():
    return [
        PaymentMethod(ref="pm_shop", kind="shop-pay", label="Shop Pay"),
        PaymentMethod(ref="pm_visa", kind="saved-card", label="Visa ending 4242"),
        PaymentMethod(ref="pm_amex", kind="saved-card", label="Amex ending 0005"),
        PaymentMethod(ref="pm_raw", kind="raw-pan-form", label="Card number"),
    ]


def test_matches_card_by_last4():
    chosen = _select_payment(methods(), CardRef(id="amex", brand="amex", last4="0005"))
    assert chosen.ref == "pm_amex"


def test_matches_by_brand_when_no_last4_hit():
    chosen = _select_payment(methods(), CardRef(id="visa", brand="visa", last4="9999"))
    assert chosen.ref == "pm_visa"  # last4 miss -> brand match


def test_no_card_ref_takes_first_native():
    assert _select_payment(methods(), None).ref == "pm_shop"


def test_no_native_returns_none():
    only_raw = [PaymentMethod(ref="r", kind="raw-pan-form", label="Card number")]
    assert _select_payment(only_raw, CardRef(id="v", brand="visa", last4="4242")) is None
