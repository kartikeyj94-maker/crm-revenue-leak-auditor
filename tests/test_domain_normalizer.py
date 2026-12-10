import pytest

from scripts.domain_normalizer import normalize_domain


@pytest.mark.parametrize("value, expected", [
    ("https://www.hubspot.com/products", "hubspot.com"),
    ("HTTP://CLAY.COM", "clay.com"),
    ("  stripe.com  ", "stripe.com"),
    ("apollo.io/pricing", "apollo.io"),
    ("www.notion.so", "notion.so"),
    ("app.hubspot.com", "app.hubspot.com"),
    ("https://example.com:443", "example.com"),
    ("https://example.com?source=crm", "example.com"),
    ("example.co.uk", "example.co.uk"),
    ("my-company.com", "my-company.com"),
])
def test_valid_domains(value, expected):
    assert normalize_domain(value) == expected


@pytest.mark.parametrize("value", [
    None,
    "",
    "   ",
    123,
    True,
    "not-a-domain",
    "bad..com",
    "hello world.com",
    "user@example.com",
    "ftp://example.com",
    "-example.com",
    "example-.com",
    "example.c",
    "127.0.0.1",
    "https://",
    "https://[invalid",
])
def test_invalid_domains(value):
    assert normalize_domain(value) is None


@pytest.mark.parametrize("value, expected", [
    ("example.com:abc", None),
    ("example.com:99999", None),
    ("example.com:0", None),
    ("example.com.", "example.com"),
    ("www.example.com.", "example.com"),
    ("example.com..", None),
    ("https://user:password@example.com", None),
])
def test_domain_edge_cases(value, expected):
    assert normalize_domain(value) == expected

def test_domain_exceeding_maximum_length():
    domain = ".".join(["a" * 63] * 4) + ".com"
    assert len(domain) > 253
    assert normalize_domain(domain) is None


def test_domain_at_maximum_length():
    domain = ".".join(["a" * 63] * 3 + ["b" * 57, "com"])
    assert len(domain) == 253
    assert normalize_domain(domain) == domain


def test_url_with_password_and_empty_username():
    url = "https" + "://" + ":secret@example.com"
    assert normalize_domain(url) is None
