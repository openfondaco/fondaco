import pytest

from fondaco.driver.total_extract import detect_currency, parse_money_to_minor


@pytest.mark.parametrize("s,expected", [
    ("$17.42", 1742),
    ("£5.00", 500),
    ("$1,234.56", 123456),
    ("1.234,56 €", 123456),   # EU format
    ("17,42 €", 1742),        # EU decimal comma
    ("Total: USD 9.99", 999),
    ("1742.00", 174200),
    ("$0.55", 55),
    ("1,999", 199900),        # comma = thousands (no 2-digit decimal)
])
def test_parse_money_to_minor(s, expected):
    assert parse_money_to_minor(s) == expected


def test_parse_money_none_when_no_number():
    assert parse_money_to_minor("Total due") is None
    assert parse_money_to_minor("") is None


@pytest.mark.parametrize("s,code", [
    ("$17.42", "USD"), ("£5", "GBP"), ("€9,99", "EUR"), ("USD 10", "USD"), ("nothing", None),
])
def test_detect_currency(s, code):
    assert detect_currency(s) == code
