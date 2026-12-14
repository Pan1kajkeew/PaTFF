"""Periodic, bounded scanning of operator-approved public feed sources."""

import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.discovery import (
    DiscoveryDomainError,
    list_discovery_sources,
    scan_discovery_source,
)

logger = logging.getLogger(__name__)


async def run_discovery_scheduler(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    allowed_hosts: frozenset[str],
    interval_seconds: int = 21600,
) -> None:
    if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int):
        raise ValueError("Discovery interval must be an integer.")
    if not 300 <= interval_seconds <= 604800:
        raise ValueError("Discovery interval must be between 300 and 604800 seconds.")

    while True:
        try:
            async with session_factory() as session:
                sources = await list_discovery_sources(session)
            for source in sources:
                if not source.enabled:
                    continue
                try:
                    result = await scan_discovery_source(
                        session_factory,
                        source_id=source.id,
                        allowed_hosts=allowed_hosts,
                    )
                    logger.info(
                        "Public feed scan completed",
                        extra={
                            "source_id": source.id,
                            "discovered": result.discovered,
                            "imported": result.imported,
                            "duplicates": result.duplicates,
                            "rejected": result.rejected,
                        },
                    )
                except DiscoveryDomainError as exc:
                    logger.warning(
                        "Public feed scan rejected",
                        extra={"source_id": source.id, "reason": str(exc)},
                    )
                except SQLAlchemyError:
                    logger.exception(
                        "Public feed scan database failure",
                        extra={"source_id": source.id},
                    )
        except asyncio.CancelledError:
            raise
        except SQLAlchemyError:
            logger.exception("Could not load public discovery sources")
        await asyncio.sleep(interval_seconds)
