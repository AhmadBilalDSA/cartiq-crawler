import pytest
from fastapi import HTTPException

from pydantic import BaseModel, ValidationError

from utils.validation import (
    DomainPathParams,
    DomainValidationMixin,
    validate_domain_name,
    validate_url_format,
)


class DomainModel(DomainValidationMixin, BaseModel):
    domain: str


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("example.com", "example.com"),
        ("https://Shop.Example.com/path?q=1", "shop.example.com"),
        ("http://example.co.uk/", "example.co.uk"),
        ("  example.com", "example.com"),
        ("  https://example.com", "example.com"),
        ("HTTPS://Example.com", "example.com"),
        ("example.com.", "example.com"),
    ],
)
@pytest.mark.parametrize(
    "validator",
    [
        validate_domain_name,
        lambda value: DomainPathParams(domain=value).domain,
        lambda value: DomainModel(domain=value).domain,
    ],
)
def test_domain_is_normalized(raw, expected, validator):
    assert validator(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "localhost",
        "-bad.com",
        "no_tld",
        "http://",
        "example.com:8080",
        "example.com..",
    ],
)
def test_bad_domain_is_rejected(raw):
    with pytest.raises(HTTPException) as err:
        validate_domain_name(raw)
    assert err.value.status_code == 422


@pytest.mark.parametrize("model", [DomainPathParams, DomainModel])
@pytest.mark.parametrize("raw", ["example.com:8080", "example.com..", "", "no_tld"])
def test_models_reject_invalid_domains(model, raw):
    with pytest.raises(ValidationError):
        model(domain=raw)


def test_url_format():
    assert validate_url_format("https://example.com/p/1") == "https://example.com/p/1"
    for bad in ["", "example.com", "ftp://example.com", "https:// example.com"]:
        with pytest.raises(HTTPException):
            validate_url_format(bad)
