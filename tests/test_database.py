import pytest
from sqlalchemy import inspect

from app.db import build_engine, initialize_database


@pytest.mark.asyncio
async def test_database_initialization_creates_expected_tables() -> None:
    engine = build_engine("sqlite+aiosqlite:///:memory:")
    try:
        await initialize_database(engine)

        async with engine.connect() as connection:
            table_names = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_table_names()
            )

        assert {
            "communities",
            "campaigns",
            "invite_links",
            "consent_records",
            "audit_logs",
        }.issubset(set(table_names))
    finally:
        await engine.dispose()
