from app.config import parse_admin_ids


def test_parse_admin_ids_handles_whitespace_and_empty_values() -> None:
    assert parse_admin_ids("123, 456,, 789 ") == frozenset({123, 456, 789})


def test_parse_admin_ids_empty_string() -> None:
    assert parse_admin_ids("") == frozenset()
