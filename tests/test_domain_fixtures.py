import json
from pathlib import Path

import pytest

from models.domain import DomainSettings, RateLimitType

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "app" / "fixtures" / "domains"
FIXTURES = sorted(FIXTURE_DIR.glob("*.json"))


def test_domain_fixture_directory_has_files():
    assert FIXTURES, f"{FIXTURE_DIR} contains no domain JSON files"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.name)
def test_domain_fixture_loads(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        pytest.fail(f"{path.name}: cannot read JSON: {exc}")

    assert isinstance(data, dict), f"{path.name}: top-level value must be a JSON object"
    assert "domain" in data, f"{path.name}: missing 'domain'"
    assert "settings" in data, f"{path.name}: missing 'settings'"

    settings = data["settings"]
    assert isinstance(settings, dict), f"{path.name}: 'settings' must be a JSON object"
    assert "sitemap_frequency" in settings, f"{path.name}: missing 'sitemap_frequency'"

    rate_limit_type = settings.get("rate_limit_type")
    assert rate_limit_type in RateLimitType.__members__, (
        f"{path.name}: rate_limit_type {rate_limit_type!r} is not one of "
        f"{', '.join(RateLimitType.__members__)}"
    )

    columns = {column.key for column in DomainSettings.__table__.columns}
    unknown = sorted(set(settings) - columns)
    assert not unknown, f"{path.name}: unknown settings keys: {', '.join(unknown)}"
