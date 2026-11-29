import pytest

from fondaco.driver.nav_guard import NavigationBlockedError, assert_navigation_allowed, host_of
from fondaco.driver.no_pan_guard import PanFieldError, assert_not_card_field, classify_card_field


# -- nav allowlist (SC3a) -------------------------------------------------

def test_default_deny_empty_allowlist_blocks():
    with pytest.raises(NavigationBlockedError):
        assert_navigation_allowed("https://shop.example.com", [])


def test_allows_host_matching_glob():
    assert assert_navigation_allowed("https://checkout.example.com/cart", ["*.example.com"]) == "checkout.example.com"


def test_blocks_host_off_allowlist():
    with pytest.raises(NavigationBlockedError, match="not on the policy"):
        assert_navigation_allowed("https://evil.test/pay", ["*.example.com"])


def test_refuses_non_http_schemes():
    for url in ("javascript:alert(1)", "file:///etc/passwd", "data:text/html,x"):
        with pytest.raises(ValueError, match="non-http"):
            assert_navigation_allowed(url, ["*"])


def test_host_of_defaults_https():
    assert host_of("shop.example.com/path") == "shop.example.com"


# -- no-PAN (SC4) ---------------------------------------------------------

def test_classifies_pan():
    for d in ("cardNumber", "cc-number", "autocomplete=cc-number", "Credit Card"):
        assert classify_card_field(d) == "pan"


def test_classifies_cvv():
    for d in ("cvv", "cvc", "Security Code", "autocomplete=cc-csc"):
        assert classify_card_field(d) == "cvv"


def test_leaves_normal_fields():
    for d in ("email", "shipping address line1", "postal_code"):
        assert classify_card_field(d) is None


def test_assert_raises_on_pan():
    with pytest.raises(PanFieldError):
        assert_not_card_field("cardNumber")


def test_assert_raises_on_cvv():
    with pytest.raises(PanFieldError, match="no-PAN invariant"):
        assert_not_card_field("security code cvv")


def test_assert_noop_for_normal():
    assert_not_card_field("email")  # no raise
