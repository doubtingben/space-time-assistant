"""Native asyncio background worker loop for periodic departure evaluation and source syncing."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from sta.config import get_settings
from sta.db import get_session_factory
from sta.services.connectors import GoogleCalendarConnector, TickTickConnector
from sta.services.notifications import dispatch_pending_alerts
from sta.services.space_time_engine import evaluate_departure_alerts

logger = logging.getLogger(__name__)


async def run_departure_check_job() -> None:
    factory = get_session_factory()
    async with factory() as db:
        try:
            alerts = await evaluate_departure_alerts(db)
            sent = await dispatch_pending_alerts(db)
            await db.commit()
            if alerts or sent:
                logger.info("Departure job: created %d alert(s), dispatched %d", len(alerts), sent)
        except Exception:
            await db.rollback()
            logger.exception("Departure check job failed")


async def run_source_sync_job() -> None:
    factory = get_session_factory()
    async with factory() as db:
        try:
            for connector in (GoogleCalendarConnector(), TickTickConnector()):
                if connector.is_configured():
                    outcome = await connector.sync(db)
                    if outcome.synced_count:
                        logger.info(
                            "Synced %s: %d item(s)", outcome.provider, outcome.synced_count
                        )
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("Source sync job failed")


class BackgroundWorkerRunner:
    """Lightweight asyncio periodic worker supervisor managed by FastAPI lifespan."""

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task[None]] = []
        self._stop_event = asyncio.Event()

    async def _periodic(self, name: str, interval_seconds: int, fn) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=max(5, interval_seconds))
                break
            except TimeoutError:
                try:
                    await fn()
                except Exception:
                    logger.exception("Periodic worker %s failed", name)

    def start(self) -> None:
        settings = get_settings()
        self._tasks = [
            asyncio.create_task(
                self._periodic(
                    "departure_check",
                    settings.sta_departure_check_interval_seconds,
                    run_departure_check_job,
                )
            ),
            asyncio.create_task(
                self._periodic(
                    "source_sync",
                    settings.sta_source_sync_interval_seconds,
                    run_source_sync_job,
                )
            ),
        ]

    async def stop(self) -> None:
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()


def create_scheduler() -> BackgroundWorkerRunner:
    return BackgroundWorkerRunner()
