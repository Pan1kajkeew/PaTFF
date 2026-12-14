"""Tests for the periodic public feed discovery scheduler."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.discovery_scheduler import run_discovery_scheduler


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


@pytest.mark.asyncio
async def test_scheduler_scans_only_enabled_sources_and_can_be_cancelled(monkeypatch):
    enabled = SimpleNamespace(id=1, enabled=True)
    disabled = SimpleNamespace(id=2, enabled=False)
    list_sources = AsyncMock(return_value=[enabled, disabled])
    scan = AsyncMock(
        return_value=SimpleNamespace(
            discovered=3, imported=2, duplicates=1, rejected=0
        )
    )
    monkeypatch.setattr(
        "app.services.discovery_scheduler.list_discovery_sources", list_sources
    )
    monkeypatch.setattr(
        "app.services.discovery_scheduler.scan_discovery_source", scan
    )

    task = asyncio.create_task(
        run_discovery_scheduler(
            lambda: FakeSession(),
            allowed_hosts=frozenset({"directory.example"}),
            interval_seconds=300,
        )
    )
    for _ in range(20):
        if scan.await_count:
            break
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert scan.await_count == 1
    assert scan.await_args.kwargs["source_id"] == 1


@pytest.mark.asyncio
async def test_scheduler_rejects_unbounded_intervals():
    with pytest.raises(ValueError, match="between 300 and 604800"):
        await run_discovery_scheduler(
            lambda: FakeSession(),
            allowed_hosts=frozenset(),
            interval_seconds=1,
        )
