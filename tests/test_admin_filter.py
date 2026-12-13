from types import SimpleNamespace

import pytest

from app.filters.admin import AdminFilter


@pytest.mark.asyncio
async def test_admin_filter_rejects_event_without_user(monkeypatch: pytest.MonkeyPatch) -> None:
    class Settings:
        admin_id_set = frozenset({123})

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())
    assert await AdminFilter()(SimpleNamespace()) is False


@pytest.mark.asyncio
async def test_admin_filter_checks_numeric_telegram_id(monkeypatch: pytest.MonkeyPatch) -> None:
    class Settings:
        admin_id_set = frozenset({123})

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())
    event = SimpleNamespace(from_user=SimpleNamespace(id=123))
    assert await AdminFilter()(event) is True


@pytest.mark.asyncio
async def test_admin_filter_rejects_non_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    class Settings:
        admin_id_set = frozenset({123})

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())
    event = SimpleNamespace(from_user=SimpleNamespace(id=456))
    assert await AdminFilter()(event) is False

@pytest.mark.asyncio
async def test_admin_filter_rejects_message_without_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    class Settings:
        admin_id_set = frozenset({123})

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())
    event = SimpleNamespace(from_user=None)
    assert await AdminFilter()(event) is False


@pytest.mark.asyncio
async def test_admin_filter_rejects_everyone_when_admin_list_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Settings:
        admin_id_set = frozenset()

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())
    event = SimpleNamespace(from_user=SimpleNamespace(id=123))
    assert await AdminFilter()(event) is False
