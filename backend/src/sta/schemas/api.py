"""Pydantic v2 API schemas shared between FastAPI routes and exported OpenAPI."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------


class PlaceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list)
    address: str | None = None
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(default=100.0, ge=15.0, le=5000.0)
    wifi_ssids: list[str] = Field(default_factory=list)
    category: str | None = None
    notes: str | None = None


class PlaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    aliases: list[str] | None = None
    address: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    radius_meters: float | None = Field(default=None, ge=15.0, le=5000.0)
    wifi_ssids: list[str] | None = None
    category: str | None = None
    notes: str | None = None


class PlaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    aliases: list[str]
    address: str | None
    latitude: float
    longitude: float
    radius_meters: float
    wifi_ssids: list[str]
    category: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Commitments
# ---------------------------------------------------------------------------

TimeMode = Literal["fixed", "deadline", "none"]
Flexibility = Literal["rigid", "movable", "optional"]
TravelMode = Literal["driving", "walking", "transit", "cycling"]
CommitmentStatus = Literal["pending", "in_progress", "completed", "cancelled", "snoozed"]
SourceType = Literal["agent_chat", "google_calendar", "ticktick", "rss", "manual"]


class CommitmentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    description: str | None = None
    time_mode: TimeMode = "fixed"
    start_at: datetime | None = None
    end_at: datetime | None = None
    due_at: datetime | None = None
    place_id: str | None = None
    raw_location: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    is_virtual: bool = False
    priority: int = Field(default=3, ge=1, le=5)
    flexibility: Flexibility = "rigid"
    prep_buffer_minutes: int = Field(default=10, ge=0, le=240)
    travel_mode: TravelMode = "driving"
    source_type: SourceType = "manual"
    source_id: str | None = None


class CommitmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    time_mode: TimeMode | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    due_at: datetime | None = None
    place_id: str | None = None
    raw_location: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    is_virtual: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=5)
    flexibility: Flexibility | None = None
    prep_buffer_minutes: int | None = Field(default=None, ge=0, le=240)
    travel_mode: TravelMode | None = None
    status: CommitmentStatus | None = None


class CommitmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str | None
    time_mode: str
    start_at: datetime | None
    end_at: datetime | None
    due_at: datetime | None
    place_id: str | None
    place: PlaceOut | None = None
    raw_location: str | None
    latitude: float | None
    longitude: float | None
    is_virtual: bool
    priority: int
    flexibility: str
    prep_buffer_minutes: int
    travel_mode: str
    source_type: str
    source_id: str | None
    status: str
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Location Ingestion & Fusion
# ---------------------------------------------------------------------------


class LocationSampleIn(BaseModel):
    source: str = Field(default="ios_gps", max_length=50)
    device_id: str | None = None
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    accuracy_meters: float = Field(default=25.0, ge=0.0)
    altitude_meters: float | None = None
    speed_mps: float | None = None
    heading_deg: float | None = None
    motion_state: str = "unknown"
    wifi_ssid: str | None = None
    battery_level: float | None = Field(default=None, ge=0.0, le=1.0)
    event_type: str | None = None  # e.g. "geofence_enter", "geofence_exit", "visit_arrival"
    place_hint_id: str | None = None
    recorded_at: datetime | None = None


class LocationBatchIn(BaseModel):
    samples: list[LocationSampleIn] = Field(..., min_length=1, max_length=200)


class UserLocationStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    latitude: float
    longitude: float
    accuracy_meters: float
    motion_state: str
    speed_mps: float | None
    heading_deg: float | None
    current_place_id: str | None
    current_place: PlaceOut | None = None
    current_place_entered_at: datetime | None
    primary_source: str
    updated_at: datetime


class LocationIngestResult(BaseModel):
    ingested_count: int
    state: UserLocationStateOut
    arrived_place: PlaceOut | None = None
    departed_place: PlaceOut | None = None
    triggered_alerts: list[AlertOut] = Field(default_factory=list)


class OwnTracksPayload(BaseModel):
    """Subset of OwnTracks HTTP JSON payload (https://owntracks.org/booklet/tech/json/)."""

    model_config = ConfigDict(extra="allow")

    lat: float | None = None
    lon: float | None = None
    acc: float | None = None
    alt: float | None = None
    vel: float | None = None  # km/h in OwnTracks
    cog: float | None = None
    batt: float | None = None  # 0..100
    tst: int | None = None  # Unix timestamp
    tid: str | None = None
    ssid: str | None = None
    event: str | None = None  # enter / leave
    desc: str | None = None


# ---------------------------------------------------------------------------
# Space-Time Engine (Departures, Conflicts, Alerts)
# ---------------------------------------------------------------------------


class DeparturePlanOut(BaseModel):
    commitment: CommitmentOut
    destination_name: str
    destination_lat: float
    destination_lon: float
    distance_meters: float
    travel_seconds: int
    prep_buffer_minutes: int
    leave_by: datetime
    minutes_until_leave: int
    urgency: Literal["at_destination", "on_track", "heads_up", "leave_now", "running_late"]
    routing_provider: str
    traffic_aware: bool


class ConflictItemOut(BaseModel):
    conflict_type: Literal["time_overlap", "transit_infeasible"]
    severity: Literal["warning", "critical"]
    first_commitment: CommitmentOut
    second_commitment: CommitmentOut
    available_gap_minutes: int
    required_travel_minutes: int
    shortfall_minutes: int
    summary: str


class ScheduleOverviewOut(BaseModel):
    generated_at: datetime
    location: UserLocationStateOut | None
    next_departure: DeparturePlanOut | None
    departure_plans: list[DeparturePlanOut]
    upcoming_commitments: list[CommitmentOut]
    space_only_commitments: list[CommitmentOut]
    current_place_commitments: list[CommitmentOut]
    conflicts: list[ConflictItemOut]


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    alert_type: str
    commitment_id: str | None
    place_id: str | None
    urgency: str
    title: str
    body: str
    payload_json: dict[str, Any]
    delivered: bool
    created_at: datetime
    delivered_at: datetime | None


# ---------------------------------------------------------------------------
# Agent Chat
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str = Field(default="default", max_length=64)


class ChatToolTrace(BaseModel):
    tool: str
    arguments: dict[str, Any]
    result_summary: str


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str
    role: str
    content: str
    tool_calls_json: list[dict[str, Any]]
    created_at: datetime


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_traces: list[ChatToolTrace] = Field(default_factory=list)
    created_commitments: list[CommitmentOut] = Field(default_factory=list)
    conflicts_detected: list[ConflictItemOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Devices & Integrations
# ---------------------------------------------------------------------------


class DeviceRegisterIn(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=120)
    platform: Literal["ios", "android"] = "ios"
    push_token: str = Field(..., min_length=1, max_length=512)
    bundle_id: str | None = None
    is_sandbox: bool = True


class IntegrationStatusOut(BaseModel):
    provider: str
    connected: bool
    configured: bool
    expires_at: datetime | None = None
    last_sync_cursor_present: bool = False
    auth_url: str | None = None


class SyncRunResultOut(BaseModel):
    provider: str
    synced_count: int
    created_count: int
    updated_count: int
    errors: list[str] = Field(default_factory=list)


LocationIngestResult.model_rebuild()
