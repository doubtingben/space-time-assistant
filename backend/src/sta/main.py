"""FastAPI application entrypoint for Space-Time Assistant (STA)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from sta import __version__
from sta.api import router
from sta.config import get_settings
from sta.db import init_db
from sta.workers import create_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    # Ensure tables exist when running locally with SQLite (Postgres uses Alembic on startup)
    if settings.sta_database_url.startswith("sqlite"):
        await init_db()

    scheduler = None
    if settings.sta_enable_workers:
        scheduler = create_scheduler()
        scheduler.start()

    try:
        yield
    finally:
        if scheduler is not None:
            await scheduler.stop()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Space-Time Assistant (STA) API",
        version=__version__,
        description=(
            "Personal geophysical space-time commitment assistant backend: "
            "multi-source location fusion, live leave-by alerts, transit conflict detection, "
            "Google Calendar & TickTick connectors, and conversational STA agent."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
