"""Base connector protocol and shared place-matching helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.models import Place


@dataclass(slots=True)
class SyncOutcome:
    provider: str
    synced_count: int = 0
    created_count: int = 0
    updated_count: int = 0
    errors: list[str] = field(default_factory=list)


class EventSourceConnector(Protocol):
    provider_name: str

    def is_configured(self) -> bool: ...

    def get_auth_url(self, state: str) -> str: ...

    async def exchange_code(self, db: AsyncSession, code: str) -> None: ...

    async def sync(self, db: AsyncSession) -> SyncOutcome: ...


async def match_place_in_text(
    db: AsyncSession,
    *texts: str | None,
    tags: list[str] | None = None,
) -> Place | None:
    """Match freeform text or tags (e.g. '@grocery', 'Trader Joe's') to a designated Place."""
    places = list((await db.execute(select(Place))).scalars().all())
    if not places:
        return None

    normalized_tags = {t.lstrip("@#").strip().lower() for t in (tags or []) if t}
    combined = " ".join(t for t in texts if t).lower()

    # 1. Exact tag match against place name or alias
    for place in places:
        candidates = [place.name.lower(), *(a.lower() for a in (place.aliases or []))]
        if any(c in normalized_tags for c in candidates if c):
            return place

    # 2. Substring match against combined text (prefer longer matches first)
    ranked: list[tuple[int, Place]] = []
    for place in places:
        candidates = [place.name.lower(), *(a.lower() for a in (place.aliases or []))]
        for c in candidates:
            if len(c) >= 3 and (c in combined or f"@{c}" in combined):
                ranked.append((len(c), place))
    if ranked:
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return ranked[0][1]

    return None
