import pytest
from pydantic import ValidationError

from app.config import Settings, parse_admin_ids


def test_parse_admin_ids_handles_whitespace_and_empty_values() -> None:
    assert parse_admin_ids("123, 456, 789 ") == frozenset({123, 456, 789})


def test_parse_admin_ids_empty_string() -> None:
    assert parse_admin_ids("") == frozenset()


@pytest.mark.parametrize("value", ["123,,456", ",123", "123,", "abc", "12.3"])
def test_parse_admin_ids_rejects_malformed_values(value: str) -> None:
    with pytest.raises(ValueError):
        parse_admin_ids(value)


@pytest.mark.parametrize("value", ["0", "-1", "123, -456"])
def test_parse_admin_ids_rejects_non_positive_values(value: str) -> None:
    with pytest.raises(ValueError):
        parse_admin_ids(value)


def test_settings_reject_invalid_admin_ids_during_construction() -> None:
    with pytest.raises(ValidationError):
        Settings(bot_token="test-token", admin_ids="123,not-a-number")


def test_settings_accept_empty_admin_list() -> None:
    settings = Settings(bot_token="test-token", admin_ids="")
    assert settings.admin_id_set == frozenset()
