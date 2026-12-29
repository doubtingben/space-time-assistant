"""Google Calendar OAuth2 and incremental sync connector."""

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
from sta.services.routing import RoutingProvider, get_routing_provider

logger = logging.getLogger(__name__)

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
_GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar.events"

_VIRTUAL_HINTS = ("zoom.us", "meet.google.com", "teams.microsoft.com", "webex.com", "http://", "https://")


def _parse_gcal_dt(dt_obj: dict[str, str] | None) -> datetime | None:
    if not dt_obj:
        return None
    if "dateTime" in dt_obj:
        raw = dt_obj["dateTime"].replace("Z", "+00:00")
        return ensure_utc(datetime.fromisoformat(raw))
    if "date" in dt_obj:
        return datetime.fromisoformat(dt_obj["date"]).replace(tzinfo=UTC)
    return None


class GoogleCalendarConnector:
    provider_name = "google_calendar"

    def __init__(
        self,
        settings: Settings | None = None,
        routing: RoutingProvider | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._routing = routing or get_routing_provider(self._settings)

    def is_configured(self) -> bool:
        return bool(self._settings.google_client_id and self._settings.google_client_secret)

    def _redirect_uri(self) -> str:
        base = self._settings.sta_public_base_url.rstrip("/")
        return f"{base}/v1/integrations/google_calendar/callback"

    def get_auth_url(self, state: str) -> str:
        params = {
            "client_id": self._settings.google_client_id,
            "redirect_uri": self._redirect_uri(),
            "response_type": "code",
            "scope": _GOOGLE_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        return f"{_GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, db: AsyncSession, code: str) -> None:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                _GOOGLE_TOKEN_URL,
                data={
                    "client_id": self._settings.google_client_id,
                    "client_secret": self._settings.google_client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": self._redirect_uri(),
                },
            )
            resp.raise_for_status()
            token_data = resp.json()

        expires_in = int(token_data.get("expires_in", 3600))
        expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)

        existing = (
            await db.execute(
                select(IntegrationCredential).where(
                    IntegrationCredential.provider == self.provider_name
                )
            )
        ).scalar_one_or_none()

        if existing is None:
            cred = IntegrationCredential(
                provider=self.provider_name,
                access_token=token_data["access_token"],
                refresh_token=token_data.get("refresh_token"),
                token_type=token_data.get("token_type", "Bearer"),
                expires_at=expires_at,
                scope=token_data.get("scope", _GOOGLE_SCOPES),
            )
            db.add(cred)
        else:
            existing.access_token = token_data["access_token"]
            if token_data.get("refresh_token"):
                existing.refresh_token = token_data["refresh_token"]
            existing.expires_at = expires_at
            existing.scope = token_data.get("scope", existing.scope)

        await db.flush()

    async def _ensure_valid_token(
        self, db: AsyncSession, cred: IntegrationCredential
    ) -> str:
        now = datetime.now(UTC)
        exp = ensure_utc(cred.expires_at)
        if exp and exp > now + timedelta(minutes=2):
            return cred.access_token
        if not cred.refresh_token:
            return cred.access_token

        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                _GOOGLE_TOKEN_URL,
                data={
                    "client_id": self._settings.google_client_id,
                    "client_secret": self._settings.google_client_secret,
                    "refresh_token": cred.refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            resp.raise_for_status()
            data = resp.json()

        cred.access_token = data["access_token"]
        cred.expires_at = now + timedelta(seconds=int(data.get("expires_in", 3600)))
        await db.flush()
        return cred.access_token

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
            outcome.errors.append("Google Calendar is not connected.")
            return outcome

        try:
            access_token = await self._ensure_valid_token(db, cred)
            params: dict[str, str] = {"singleEvents": "true", "maxResults": "250"}
            if cred.sync_cursor:
                params["syncToken"] = cred.sync_cursor
            else:
                now = datetime.now(UTC)
                params["timeMin"] = (now - timedelta(days=1)).isoformat()
                params["timeMax"] = (now + timedelta(days=30)).isoformat()

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    _GOOGLE_EVENTS_URL,
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if resp.status_code == 410 and cred.sync_cursor:
                    # Expired syncToken — reset and do a full window fetch
                    cred.sync_cursor = None
                    now = datetime.now(UTC)
                    resp = await client.get(
                        _GOOGLE_EVENTS_URL,
                        params={
                            "singleEvents": "true",
                            "maxResults": "250",
                            "timeMin": (now - timedelta(days=1)).isoformat(),
                            "timeMax": (now + timedelta(days=30)).isoformat(),
                        },
                        headers={"Authorization": f"Bearer {access_token}"},
                    )
                resp.raise_for_status()
                payload = resp.json()

            items = payload.get("items") or []
            for event in items:
                await self._upsert_event(db, event, outcome)

            if payload.get("nextSyncToken"):
                cred.sync_cursor = payload["nextSyncToken"]
            await db.flush()
        except Exception as exc:
            logger.exception("Google Calendar sync error")
            outcome.errors.append(str(exc))

        return outcome

    async def _upsert_event(
        self, db: AsyncSession, event: dict, outcome: SyncOutcome
    ) -> None:
        source_id = str(event.get("id", ""))
        if not source_id:
            return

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

        if event.get("status") == "cancelled":
            if existing is not None:
                existing.status = "cancelled"
                outcome.updated_count += 1
                outcome.synced_count += 1
            return

        title = str(event.get("summary") or "(Untitled Event)")
        description = event.get("description")
        raw_location = event.get("location")
        start_at = _parse_gcal_dt(event.get("start"))
        end_at = _parse_gcal_dt(event.get("end"))
        etag = event.get("etag")

        is_virtual = bool(event.get("hangoutLink")) or (
            bool(raw_location) and any(h in raw_location.lower() for h in _VIRTUAL_HINTS)
        )

        place = await match_place_in_text(db, raw_location, title)
        lat: float | None = place.latitude if place else None
        lon: float | None = place.longitude if place else None

        if place is None and raw_location and not is_virtual:
            geo = await self._routing.geocode(raw_location)
            if geo:
                lat = geo.latitude
                lon = geo.longitude

        if existing is None:
            commitment = Commitment(
                title=title,
                description=description,
                time_mode="fixed" if start_at else "none",
                start_at=start_at,
                end_at=end_at,
                place_id=place.id if place else None,
                raw_location=raw_location,
                latitude=lat,
                longitude=lon,
                is_virtual=is_virtual,
                source_type=self.provider_name,
                source_id=source_id,
                external_etag=etag,
                prep_buffer_minutes=self._settings.sta_default_prep_buffer_minutes,
                metadata_json={"htmlLink": event.get("htmlLink")},
            )
            db.add(commitment)
            outcome.created_count += 1
        else:
            existing.title = title
            existing.description = description
            existing.start_at = start_at
            existing.end_at = end_at
            existing.raw_location = raw_location
            existing.is_virtual = is_virtual
            if place:
                existing.place_id = place.id
                existing.latitude = place.latitude
                existing.longitude = place.longitude
            elif lat is not None and lon is not None:
                existing.latitude = lat
                existing.longitude = lon
            existing.external_etag = etag
            outcome.updated_count += 1

        outcome.synced_count += 1
