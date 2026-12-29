"""TickTick Open API OAuth2 and task/space-commitment sync connector."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.config import Settings, get_settings
from sta.models import Commitment, IntegrationCredential
from sta.services.connectors.base import SyncOutcome, match_place_in_text
from sta.services.location_fusion import ensure_utc

logger = logging.getLogger(__name__)

_TICKTICK_AUTH_URL = "https://ticktick.com/oauth/authorize"
_TICKTICK_TOKEN_URL = "https://ticktick.com/oauth/token"
_TICKTICK_API_BASE = "https://api.ticktick.com/open/v1"
_TICKTICK_SCOPE = "tasks:read tasks:write"

# Map TickTick priority (0=none, 1=low, 3=medium, 5=high) -> STA 1..5
_PRIORITY_MAP = {0: 2, 1: 2, 3: 3, 5: 5}


def _parse_ticktick_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        # TickTick commonly formats as "2026-12-15T14:30:00+0000"
        cleaned = raw.replace("Z", "+00:00")
        if len(cleaned) >= 5 and cleaned[-5] in {"+", "-"} and ":" not in cleaned[-5:]:
            cleaned = cleaned[:-2] + ":" + cleaned[-2:]
        return ensure_utc(datetime.fromisoformat(cleaned))
    except ValueError:
        return None


class TickTickConnector:
    provider_name = "ticktick"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def is_configured(self) -> bool:
        return bool(self._settings.ticktick_client_id and self._settings.ticktick_client_secret)

    def _redirect_uri(self) -> str:
        base = self._settings.sta_public_base_url.rstrip("/")
        return f"{base}/v1/integrations/ticktick/callback"

    def get_auth_url(self, state: str) -> str:
        params = {
            "client_id": self._settings.ticktick_client_id,
            "scope": _TICKTICK_SCOPE,
            "state": state,
            "redirect_uri": self._redirect_uri(),
            "response_type": "code",
        }
        return f"{_TICKTICK_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, db: AsyncSession, code: str) -> None:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                _TICKTICK_TOKEN_URL,
                auth=(self._settings.ticktick_client_id, self._settings.ticktick_client_secret),
                data={
                    "code": code,
                    "grant_type": "authorization_code",
                    "scope": _TICKTICK_SCOPE,
                    "redirect_uri": self._redirect_uri(),
                },
            )
            resp.raise_for_status()
            token_data = resp.json()

        expires_in = int(token_data.get("expires_in", 3600 * 24 * 30))
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)

        existing = (
            await db.execute(
                select(IntegrationCredential).where(
                    IntegrationCredential.provider == self.provider_name
                )
            )
        ).scalar_one_or_none()

        if existing is None:
            db.add(
                IntegrationCredential(
                    provider=self.provider_name,
                    access_token=token_data["access_token"],
                    refresh_token=token_data.get("refresh_token"),
                    token_type=token_data.get("token_type", "Bearer"),
                    expires_at=expires_at,
                    scope=token_data.get("scope", _TICKTICK_SCOPE),
                )
            )
        else:
            existing.access_token = token_data["access_token"]
            if token_data.get("refresh_token"):
                existing.refresh_token = token_data["refresh_token"]
            existing.expires_at = expires_at
        await db.flush()

    async def sync(self, db: AsyncSession) -> SyncOutcome:
        outcome = SyncOutcome(provider=self.provider_name)
        cred = (
            await db.execute(
                select(IntegrationCredential).where(
                    IntegrationCredential.provider == self.provider_name
                )
            )
        ).scalar_one_or_none()
        if cred is None:
            outcome.errors.append("TickTick is not connected.")
            return outcome

        headers = {"Authorization": f"Bearer {cred.access_token}"}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                proj_resp = await client.get(f"{_TICKTICK_API_BASE}/project", headers=headers)
                proj_resp.raise_for_status()
                projects = proj_resp.json() or []

                # Include inbox plus all user projects
                project_entries: list[tuple[str, str]] = [("inbox", "Inbox")]
                for p in projects:
                    if p.get("id"):
                        project_entries.append((str(p["id"]), str(p.get("name") or "")))

                for project_id, project_name in project_entries:
                    data_resp = await client.get(
                        f"{_TICKTICK_API_BASE}/project/{project_id}/data",
                        headers=headers,
                    )
                    if data_resp.status_code == 404:
                        continue
                    data_resp.raise_for_status()
                    tasks = (data_resp.json() or {}).get("tasks") or []
                    for task in tasks:
                        await self._upsert_task(db, task, project_name, outcome)

            await db.flush()
        except Exception as exc:
            logger.exception("TickTick sync error")
            outcome.errors.append(str(exc))

        return outcome

    async def _upsert_task(
        self,
        db: AsyncSession,
        task: dict,
        project_name: str,
        outcome: SyncOutcome,
    ) -> None:
        source_id = str(task.get("id", ""))
        if not source_id:
            return

        title = str(task.get("title") or "(Untitled Task)")
        content = task.get("content") or task.get("desc")
        tags = list(task.get("tags") or [])
        start_at = _parse_ticktick_dt(task.get("startDate"))
        due_at = _parse_ticktick_dt(task.get("dueDate"))
        is_all_day = bool(task.get("isAllDay", False))

        # Status: 0 = normal/open, 2 = completed
        status = "completed" if int(task.get("status", 0)) == 2 else "pending"
        priority = _PRIORITY_MAP.get(int(task.get("priority", 0)), 3)

        # Match a designated Place from tags, project name (e.g. "Grocery"), title, or content
        place = await match_place_in_text(db, title, content, project_name, tags=tags)

        # Determine time_mode: timed event -> fixed; dated task -> deadline; untimed -> space-only!
        if start_at and not is_all_day:
            time_mode = "fixed"
            end_at = due_at if (due_at and due_at > start_at) else (start_at + timedelta(minutes=30))
        elif due_at:
            time_mode = "deadline"
            end_at = None
        else:
            time_mode = "none"
            end_at = None

        existing = (
            await db.execute(
                select(Commitment).where(
                    and_(
                        Commitment.source_type == self.provider_name,
                        Commitment.source_id == source_id,
                    )
                )
            )
        ).scalar_one_or_none()

        if existing is None:
            db.add(
                Commitment(
                    title=title,
                    description=content,
                    time_mode=time_mode,
                    start_at=start_at if time_mode == "fixed" else None,
                    end_at=end_at,
                    due_at=due_at,
                    place_id=place.id if place else None,
                    latitude=place.latitude if place else None,
                    longitude=place.longitude if place else None,
                    priority=priority,
                    flexibility="movable",
                    prep_buffer_minutes=self._settings.sta_default_prep_buffer_minutes,
                    source_type=self.provider_name,
                    source_id=source_id,
                    status=status,
                    metadata_json={"projectId": task.get("projectId"), "projectName": project_name, "tags": tags},
                )
            )
            outcome.created_count += 1
        else:
            existing.title = title
            existing.description = content
            existing.time_mode = time_mode
            existing.start_at = start_at if time_mode == "fixed" else None
            existing.end_at = end_at
            existing.due_at = due_at
            existing.priority = priority
            existing.status = status
            if place:
                existing.place_id = place.id
                existing.latitude = place.latitude
                existing.longitude = place.longitude
            outcome.updated_count += 1

        outcome.synced_count += 1
