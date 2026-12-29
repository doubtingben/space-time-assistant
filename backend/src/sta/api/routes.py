"""REST API routes for Space-Time Assistant (STA)."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import asc, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.api.deps import require_api_token
from sta.config import Settings, get_settings
from sta.db import get_db
from sta.models import (
    AlertRecord,
    ChatMessage,
    Commitment,
    DeviceRegistration,
    IntegrationCredential,
    Place,
    UserLocationState,
)
from sta.schemas import (
    AlertOut,
    ChatMessageOut,
    ChatRequest,
    ChatResponse,
    CommitmentCreate,
    CommitmentOut,
    CommitmentUpdate,
    DeviceRegisterIn,
    IntegrationStatusOut,
    LocationBatchIn,
    LocationIngestResult,
    LocationSampleIn,
    OwnTracksPayload,
    PlaceCreate,
    PlaceOut,
    PlaceUpdate,
    ScheduleOverviewOut,
    SyncRunResultOut,
    UserLocationStateOut,
)
from sta.services.agent import run_agent_turn
from sta.services.connectors import GoogleCalendarConnector, TickTickConnector
from sta.services.location_fusion import ingest_location_samples
from sta.services.notifications import dispatch_pending_alerts
from sta.services.routing import get_routing_provider
from sta.services.space_time_engine import (
    build_schedule_overview,
    evaluate_arrival_alerts,
    evaluate_departure_alerts,
)

router = APIRouter()
# In-memory OAuth CSRF state cache (single-user local host)
_OAUTH_STATES: set[str] = set()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@router.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "space-time-assistant"}


# ---------------------------------------------------------------------------
# Consolidated Space-Time Overview
# ---------------------------------------------------------------------------


@router.get(
    "/v1/schedule/overview",
    response_model=ScheduleOverviewOut,
    tags=["schedule"],
    dependencies=[Depends(require_api_token)],
)
async def get_schedule_overview(
    window_hours: int = Query(default=72, ge=1, le=336),
    db: AsyncSession = Depends(get_db),
) -> ScheduleOverviewOut:
    return await build_schedule_overview(db, window_hours=window_hours)


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------


@router.get(
    "/v1/places",
    response_model=list[PlaceOut],
    tags=["places"],
    dependencies=[Depends(require_api_token)],
)
async def list_places(db: AsyncSession = Depends(get_db)) -> list[Place]:
    res = await db.execute(select(Place).order_by(asc(Place.name)))
    return list(res.scalars().all())


@router.post(
    "/v1/places",
    response_model=PlaceOut,
    status_code=status.HTTP_201_CREATED,
    tags=["places"],
    dependencies=[Depends(require_api_token)],
)
async def create_place(
    body: PlaceCreate,
    db: AsyncSession = Depends(get_db),
) -> Place:
    place = Place(**body.model_dump())
    db.add(place)
    await db.commit()
    await db.refresh(place)
    return place


@router.patch(
    "/v1/places/{place_id}",
    response_model=PlaceOut,
    tags=["places"],
    dependencies=[Depends(require_api_token)],
)
async def update_place(
    place_id: str,
    body: PlaceUpdate,
    db: AsyncSession = Depends(get_db),
) -> Place:
    place = await db.get(Place, place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(place, k, v)
    await db.commit()
    await db.refresh(place)
    return place


@router.delete(
    "/v1/places/{place_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    tags=["places"],
    dependencies=[Depends(require_api_token)],
)
async def delete_place(
    place_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    place = await db.get(Place, place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place not found")
    await db.delete(place)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Commitments
# ---------------------------------------------------------------------------


@router.get(
    "/v1/commitments",
    response_model=list[CommitmentOut],
    tags=["commitments"],
    dependencies=[Depends(require_api_token)],
)
async def list_commitments(
    status_filter: str | None = Query(default=None, alias="status"),
    time_mode: str | None = Query(default=None),
    place_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> list[Commitment]:
    stmt = select(Commitment)
    if status_filter:
        stmt = stmt.where(Commitment.status == status_filter)
    if time_mode:
        stmt = stmt.where(Commitment.time_mode == time_mode)
    if place_id:
        stmt = stmt.where(Commitment.place_id == place_id)
    stmt = stmt.order_by(asc(Commitment.start_at), desc(Commitment.priority))
    return list((await db.execute(stmt)).scalars().all())


@router.post(
    "/v1/commitments",
    response_model=CommitmentOut,
    status_code=status.HTTP_201_CREATED,
    tags=["commitments"],
    dependencies=[Depends(require_api_token)],
)
async def create_commitment(
    body: CommitmentCreate,
    db: AsyncSession = Depends(get_db),
) -> Commitment:
    data = body.model_dump()
    if data.get("place_id"):
        place = await db.get(Place, data["place_id"])
        if place is None:
            raise HTTPException(status_code=404, detail="Referenced place_id not found")
        if data.get("latitude") is None:
            data["latitude"] = place.latitude
            data["longitude"] = place.longitude
    elif data.get("raw_location") and not data.get("is_virtual") and data.get("latitude") is None:
        geo = await get_routing_provider().geocode(data["raw_location"])
        if geo:
            data["latitude"] = geo.latitude
            data["longitude"] = geo.longitude

    commitment = Commitment(**data)
    db.add(commitment)
    await db.commit()
    await db.refresh(commitment)
    return commitment


@router.patch(
    "/v1/commitments/{commitment_id}",
    response_model=CommitmentOut,
    tags=["commitments"],
    dependencies=[Depends(require_api_token)],
)
async def update_commitment(
    commitment_id: str,
    body: CommitmentUpdate,
    db: AsyncSession = Depends(get_db),
) -> Commitment:
    commitment = await db.get(Commitment, commitment_id)
    if commitment is None:
        raise HTTPException(status_code=404, detail="Commitment not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(commitment, k, v)
    await db.commit()
    await db.refresh(commitment)
    return commitment


@router.delete(
    "/v1/commitments/{commitment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    tags=["commitments"],
    dependencies=[Depends(require_api_token)],
)
async def delete_commitment(
    commitment_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    commitment = await db.get(Commitment, commitment_id)
    if commitment is None:
        raise HTTPException(status_code=404, detail="Commitment not found")
    await db.delete(commitment)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Multi-Source Location Tracking & Webhooks
# ---------------------------------------------------------------------------


async def _ingest_and_evaluate(
    db: AsyncSession,
    samples: list[LocationSampleIn],
) -> LocationIngestResult:
    outcome = await ingest_location_samples(db, samples)
    alerts: list[AlertRecord] = []
    if outcome.arrived_place is not None:
        alerts.extend(await evaluate_arrival_alerts(db, outcome.arrived_place))
    alerts.extend(await evaluate_departure_alerts(db))
    await dispatch_pending_alerts(db)
    await db.commit()

    return LocationIngestResult(
        ingested_count=outcome.ingested_count,
        state=UserLocationStateOut.model_validate(outcome.state),
        arrived_place=(
            PlaceOut.model_validate(outcome.arrived_place) if outcome.arrived_place else None
        ),
        departed_place=(
            PlaceOut.model_validate(outcome.departed_place) if outcome.departed_place else None
        ),
        triggered_alerts=[AlertOut.model_validate(a) for a in alerts],
    )


@router.post(
    "/v1/location/samples",
    response_model=LocationIngestResult,
    tags=["location"],
    dependencies=[Depends(require_api_token)],
)
async def post_location_samples(
    body: LocationBatchIn,
    db: AsyncSession = Depends(get_db),
) -> LocationIngestResult:
    return await _ingest_and_evaluate(db, body.samples)


@router.get(
    "/v1/location/current",
    response_model=UserLocationStateOut | None,
    tags=["location"],
    dependencies=[Depends(require_api_token)],
)
async def get_current_location(
    db: AsyncSession = Depends(get_db),
) -> UserLocationState | None:
    return await db.get(UserLocationState, "current")


@router.post(
    "/v1/location/webhooks/owntracks",
    tags=["location"],
    dependencies=[Depends(require_api_token)],
)
async def webhook_owntracks(
    payload: OwnTracksPayload,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """OwnTracks HTTP ingestion endpoint (returns empty JSON array per OwnTracks spec)."""
    if payload.lat is None or payload.lon is None:
        return []
    recorded = (
        datetime.fromtimestamp(payload.tst, tz=UTC) if payload.tst else datetime.now(UTC)
    )
    speed_mps = (payload.vel / 3.6) if payload.vel is not None else None
    event_type = None
    if payload.event == "enter":
        event_type = "geofence_enter"
    elif payload.event == "leave":
        event_type = "geofence_exit"

    sample = LocationSampleIn(
        source="owntracks",
        device_id=payload.tid or "owntracks",
        latitude=payload.lat,
        longitude=payload.lon,
        accuracy_meters=payload.acc if payload.acc is not None else 35.0,
        altitude_meters=payload.alt,
        speed_mps=speed_mps,
        heading_deg=payload.cog,
        wifi_ssid=payload.ssid,
        battery_level=(payload.batt / 100.0) if payload.batt is not None else None,
        event_type=event_type,
        recorded_at=recorded,
    )
    await _ingest_and_evaluate(db, [sample])
    return []


@router.post(
    "/v1/location/webhooks/generic",
    response_model=LocationIngestResult,
    tags=["location"],
    dependencies=[Depends(require_api_token)],
)
async def webhook_generic_location(
    sample: LocationSampleIn,
    db: AsyncSession = Depends(get_db),
) -> LocationIngestResult:
    """Generic single-sample webhook for Home Assistant, iOS Shortcuts, or IoT trackers."""
    return await _ingest_and_evaluate(db, [sample])


# ---------------------------------------------------------------------------
# STA Conversational Agent
# ---------------------------------------------------------------------------


@router.post(
    "/v1/chat",
    response_model=ChatResponse,
    tags=["agent"],
    dependencies=[Depends(require_api_token)],
)
async def post_chat(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
) -> ChatResponse:
    response = await run_agent_turn(db, body.message, session_id=body.session_id)
    await db.commit()
    return response


@router.get(
    "/v1/chat/history",
    response_model=list[ChatMessageOut],
    tags=["agent"],
    dependencies=[Depends(require_api_token)],
)
async def get_chat_history(
    session_id: str = Query(default="default"),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> list[ChatMessage]:
    res = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(desc(ChatMessage.created_at))
        .limit(limit)
    )
    return list(reversed(res.scalars().all()))


# ---------------------------------------------------------------------------
# Alerts & Push Device Registration
# ---------------------------------------------------------------------------


@router.get(
    "/v1/alerts",
    response_model=list[AlertOut],
    tags=["notifications"],
    dependencies=[Depends(require_api_token)],
)
async def list_alerts(
    limit: int = Query(default=30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> list[AlertRecord]:
    res = await db.execute(
        select(AlertRecord).order_by(desc(AlertRecord.created_at)).limit(limit)
    )
    return list(res.scalars().all())


@router.post(
    "/v1/alerts/{alert_id}/ack",
    response_model=AlertOut,
    tags=["notifications"],
    dependencies=[Depends(require_api_token)],
)
async def acknowledge_alert(
    alert_id: str,
    db: AsyncSession = Depends(get_db),
) -> AlertRecord:
    alert = await db.get(AlertRecord, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.delivered = True
    alert.delivered_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(alert)
    return alert


@router.post(
    "/v1/devices/register",
    tags=["notifications"],
    dependencies=[Depends(require_api_token)],
)
async def register_device(
    body: DeviceRegisterIn,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    existing = (
        await db.execute(
            select(DeviceRegistration).where(DeviceRegistration.device_id == body.device_id)
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if existing is None:
        db.add(
            DeviceRegistration(
                device_id=body.device_id,
                platform=body.platform,
                push_token=body.push_token,
                bundle_id=body.bundle_id,
                is_sandbox=body.is_sandbox,
                last_seen_at=now,
                created_at=now,
            )
        )
    else:
        existing.push_token = body.push_token
        existing.bundle_id = body.bundle_id
        existing.is_sandbox = body.is_sandbox
        existing.last_seen_at = now
    await db.commit()
    return {"status": "registered", "device_id": body.device_id}


# ---------------------------------------------------------------------------
# Event Source Integrations (Google Calendar & TickTick OAuth2 + Sync)
# ---------------------------------------------------------------------------


def _get_connector(provider: str, settings: Settings):
    if provider == "google_calendar":
        return GoogleCalendarConnector(settings=settings)
    if provider == "ticktick":
        return TickTickConnector(settings=settings)
    raise HTTPException(status_code=404, detail=f"Unsupported provider: {provider}")


@router.get(
    "/v1/integrations/status",
    response_model=list[IntegrationStatusOut],
    tags=["integrations"],
    dependencies=[Depends(require_api_token)],
)
async def integrations_status(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[IntegrationStatusOut]:
    creds = {
        c.provider: c
        for c in (await db.execute(select(IntegrationCredential))).scalars().all()
    }
    statuses: list[IntegrationStatusOut] = []
    for provider in ("google_calendar", "ticktick"):
        connector = _get_connector(provider, settings)
        cred = creds.get(provider)
        auth_url = None
        if connector.is_configured():
            state = f"{provider}:{secrets.token_urlsafe(16)}"
            _OAUTH_STATES.add(state)
            auth_url = connector.get_auth_url(state)
        statuses.append(
            IntegrationStatusOut(
                provider=provider,
                connected=cred is not None,
                configured=connector.is_configured(),
                expires_at=cred.expires_at if cred else None,
                last_sync_cursor_present=bool(cred and cred.sync_cursor),
                auth_url=auth_url,
            )
        )
    return statuses


@router.get(
    "/v1/integrations/{provider}/callback",
    response_class=HTMLResponse,
    tags=["integrations"],
)
async def integration_oauth_callback(
    provider: str,
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    if state not in _OAUTH_STATES:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")
    _OAUTH_STATES.discard(state)

    connector = _get_connector(provider, settings)
    await connector.exchange_code(db, code)
    await connector.sync(db)
    await db.commit()

    return HTMLResponse(
        content=(
            "<!doctype html><html><body style='font-family:-apple-system,sans-serif;padding:2rem;'>"
            f"<h2>Connected {provider} to Space-Time Assistant</h2>"
            "<p>Initial sync complete. You may now return to the STA app.</p>"
            f"<script>window.location.href='sta://oauth-complete?provider={provider}';</script>"
            "</body></html>"
        )
    )


@router.post(
    "/v1/integrations/{provider}/sync",
    response_model=SyncRunResultOut,
    tags=["integrations"],
    dependencies=[Depends(require_api_token)],
)
async def trigger_integration_sync(
    provider: str,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SyncRunResultOut:
    connector = _get_connector(provider, settings)
    outcome = await connector.sync(db)
    await db.commit()
    return SyncRunResultOut(
        provider=outcome.provider,
        synced_count=outcome.synced_count,
        created_count=outcome.created_count,
        updated_count=outcome.updated_count,
        errors=outcome.errors,
    )
