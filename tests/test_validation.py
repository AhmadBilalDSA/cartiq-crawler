import pytest
from fastapi import HTTPException

from utils.validation import validate_domain_name, validate_url_format


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("example.com", "example.com"),
        ("https://Shop.Example.com/path?q=1", "shop.example.com"),
        ("http://example.co.uk/", "example.co.uk"),
        ("  example.com", "example.com"),
    ],
)
def test_domain_is_normalized(raw, expected):
    assert validate_domain_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "localhost", "-bad.com", "no_tld", "http://"])
def test_bad_domain_is_rejected(raw):
    with pytest.raises(HTTPException) as err:
        validate_domain_name(raw)
    assert err.value.status_code == 422


def test_url_format():
    assert validate_url_format("https://example.com/p/1") == "https://example.com/p/1"
    for bad in ["", "example.com", "ftp://example.com", "https:// example.com"]:
        with pytest.raises(HTTPException):
            validate_url_format(bad)
