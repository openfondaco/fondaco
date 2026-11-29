from fondaco.vault.prefs import CardRef
from fondaco.vault.profile import Address, Profile, profile_from_dict, profile_to_dict, profile_to_prefs
from fondaco.vault.store import VaultStore


def make_profile(**over) -> Profile:
    base = dict(
        id="ada",
        email="ada@example.com",
        shipping=Address(name="Ada Lovelace", line1="1 Analytical Way", line2="Apt 2", city="London", state=None, postal_code="EC1A 1AA", country="GB", phone="+44 20 7946 0000"),
        cards=[
            CardRef(id="visa", brand="visa", last4="4242", label="Personal Visa"),
            CardRef(id="amex", brand="amex", last4="0005", label="Amex"),
        ],
        default_card_id="amex",
    )
    base.update(over)
    return Profile(**base)


def test_select_card_default_specified_first():
    p = make_profile()
    assert p.select_card().id == "amex"            # default
    assert p.select_card("visa").id == "visa"      # specified
    assert p.select_card("nope") is None           # unknown
    assert make_profile(cards=[], default_card_id=None).select_card() is None


def test_billing_defaults_to_shipping():
    p = make_profile()
    assert p.billing_address() is p.shipping
    other = Address(name="Ada", line1="2 Billing Rd", city="York", postal_code="YO1", country="GB")
    assert make_profile(billing=other).billing_address() is other


def test_profile_to_prefs_resolves_shipping_email_card():
    prefs = profile_to_prefs(make_profile())
    assert prefs.shipping.line1 == "1 Analytical Way" and prefs.shipping.line2 == "Apt 2"
    assert prefs.contact.email == "ada@example.com" and prefs.contact.phone == "+44 20 7946 0000"
    assert prefs.card.id == "amex"                 # default card
    assert profile_to_prefs(make_profile(), card_id="visa").card.id == "visa"


def test_profile_dict_roundtrip():
    p = make_profile()
    assert profile_from_dict(profile_to_dict(p)) == p


def test_vault_stores_multiple_profiles(tmp_path):
    store = VaultStore(str(tmp_path))
    store.save_profile(make_profile(id="ada"))
    store.save_profile(make_profile(id="bob", email="bob@example.com"))
    assert store.list_profiles() == ["ada", "bob"]
    assert store.load_profile("bob").email == "bob@example.com"
    # encrypted at rest
    assert b"ada@example.com" not in (tmp_path / "profiles.enc").read_bytes()
    store.delete_profile("ada")
    assert store.list_profiles() == ["bob"]
    assert store.load_profile("ada") is None


def test_billing_resolves_from_profile():
    from fondaco.vault.prefs import resolve_pref
    prefs = profile_to_prefs(make_profile())
    assert prefs.billing is not None
    assert resolve_pref(prefs, "billing.line1") == "1 Analytical Way"  # defaults to shipping
    from fondaco.vault.profile import Address
    other = Address(name="Ada", line1="9 Billing St", city="York", postal_code="YO1", country="GB")
    prefs2 = profile_to_prefs(make_profile(billing=other))
    assert resolve_pref(prefs2, "billing.line1") == "9 Billing St"
