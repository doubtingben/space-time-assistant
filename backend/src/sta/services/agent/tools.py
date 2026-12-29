"""Tool definitions and executors available to the STA conversational agent."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.models import Commitment, Place, UserPreference
from sta.schemas import CommitmentOut, ConflictItemOut
from sta.services.connectors import GoogleCalendarConnector, TickTickConnector
from sta.services.location_fusion import ensure_utc
from sta.services.space_time_engine import build_schedule_overview

AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "name": "run_planning_session",
        "description": (
            "Inspect the user's live location, upcoming commitments, departure countdowns, "
            "space-time transit conflicts, and untimed tasks available at the user's current location."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "window_hours": {
                    "type": "integer",
                    "description": "Hours ahead to evaluate (default 48).",
                }
            },
        },
    },
    {
        "name": "create_commitment",
        "description": (
            "Create a new Space-Time commitment: either a fixed timed event, a deadline task, "
            "or a space-only untimed reminder tied to a designated Place (time_mode='none')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "description": {"type": "string"},
                "time_mode": {"type": "string", "enum": ["fixed", "deadline", "none"]},
                "start_at": {"type": "string", "description": "ISO-8601 timestamp (UTC or offset)"},
                "end_at": {"type": "string", "description": "ISO-8601 timestamp"},
                "due_at": {"type": "string", "description": "ISO-8601 timestamp"},
                "place_name": {"type": "string", "description": "Name or alias of a designated Place"},
                "raw_location": {"type": "string", "description": "Address or venue text"},
                "priority": {"type": "integer", "minimum": 1, "maximum": 5},
                "flexibility": {"type": "string", "enum": ["rigid", "movable", "optional"]},
                "travel_mode": {"type": "string", "enum": ["driving", "walking", "transit", "cycling"]},
                "prep_buffer_minutes": {"type": "integer", "minimum": 0, "maximum": 240},
            },
            "required": ["title"],
        },
    },
    {
        "name": "update_commitment",
        "description": (
            "Update an existing commitment (reschedule start/end time, mark completed/cancelled, "
            "change priority, flexibility, or travel mode)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "commitment_id": {"type": "string"},
                "title": {"type": "string"},
                "start_at": {"type": "string"},
                "end_at": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": ["pending", "in_progress", "completed", "cancelled", "snoozed"],
                },
                "priority": {"type": "integer", "minimum": 1, "maximum": 5},
                "flexibility": {"type": "string", "enum": ["rigid", "movable", "optional"]},
                "travel_mode": {"type": "string", "enum": ["driving", "walking", "transit", "cycling"]},
                "prep_buffer_minutes": {"type": "integer", "minimum": 0, "maximum": 240},
            },
            "required": ["commitment_id"],
        },
    },
    {
        "name": "upsert_place",
        "description": "Create or update a designated physical Place (with coordinates and geofence radius).",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "latitude": {"type": "number"},
                "longitude": {"type": "number"},
                "radius_meters": {"type": "number"},
                "address": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "wifi_ssids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["name", "latitude", "longitude"],
        },
    },
    {
        "name": "set_preference",
        "description": (
            "Store a user assistant preference (e.g. default_travel_mode, "
            "quiet_hours, prep_buffer_minutes)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "value": {"description": "JSON-serializable preference value"},
            },
            "required": ["key", "value"],
        },
    },
    {
        "name": "sync_sources",
        "description": "Trigger an immediate sync from connected event sources (Google Calendar and TickTick).",
        "parameters": {"type": "object", "properties": {}},
    },
]


@dataclass(slots=True)
class ToolExecutionContext:
    created_commitments: list[CommitmentOut] = field(default_factory=list)
    conflicts_detected: list[ConflictItemOut] = field(default_factory=list)


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    return ensure_utc(datetime.fromisoformat(raw.replace("Z", "+00:00")))


async def _find_place_by_name(db: AsyncSession, name: str | None) -> Place | None:
    if not name:
        return None
    target = name.strip().lower()
    places = list((await db.execute(select(Place))).scalars().all())
    for place in places:
        if place.name.lower() == target or any(a.lower() == target for a in (place.aliases or [])):
            return place
    for place in places:
        if target in place.name.lower():
            return place
    return None


async def execute_tool(
    db: AsyncSession,
    name: str,
    arguments: dict[str, Any],
    ctx: ToolExecutionContext,
) -> tuple[str, str]:
    """Execute a tool call and return (json_payload_for_llm, short_human_summary)."""
    if name == "run_planning_session":
        window_hours = int(arguments.get("window_hours", 48))
        overview = await build_schedule_overview(db, window_hours=window_hours)
        ctx.conflicts_detected = overview.conflicts

        result = {
            "current_location": (
                {
                    "lat": overview.location.latitude,
                    "lon": overview.location.longitude,
                    "motion_state": overview.location.motion_state,
                    "place": overview.location.current_place.name
                    if overview.location.current_place
                    else None,
                }
                if overview.location
                else None
            ),
            "next_departure": (
                {
                    "commitment_id": overview.next_departure.commitment.id,
                    "title": overview.next_departure.commitment.title,
                    "destination": overview.next_departure.destination_name,
                    "leave_by": overview.next_departure.leave_by.isoformat(),
                    "minutes_until_leave": overview.next_departure.minutes_until_leave,
                    "urgency": overview.next_departure.urgency,
                }
                if overview.next_departure
                else None
            ),
            "upcoming_count": len(overview.upcoming_commitments),
            "upcoming": [
                {
                    "id": c.id,
                    "title": c.title,
                    "start_at": c.start_at.isoformat() if c.start_at else None,
                    "priority": c.priority,
                    "flexibility": c.flexibility,
                    "place": c.place.name if c.place else c.raw_location,
                }
                for c in overview.upcoming_commitments[:10]
            ],
            "current_place_tasks": [c.title for c in overview.current_place_commitments],
            "space_only_count": len(overview.space_only_commitments),
            "conflicts": [
                {
                    "type": c.conflict_type,
                    "severity": c.severity,
                    "summary": c.summary,
                    "first_id": c.first_commitment.id,
                    "second_id": c.second_commitment.id,
                }
                for c in overview.conflicts
            ],
        }
        summary = (
            f"Evaluated {len(overview.upcoming_commitments)} upcoming, "
            f"{len(overview.conflicts)} conflict(s), "
            f"{len(overview.current_place_commitments)} local space-only task(s)."
        )
        return json.dumps(result), summary

    if name == "create_commitment":
        place = await _find_place_by_name(db, arguments.get("place_name"))
        time_mode = str(arguments.get("time_mode") or ("fixed" if arguments.get("start_at") else "none"))
        commitment = Commitment(
            title=str(arguments["title"]),
            description=arguments.get("description"),
            time_mode=time_mode,
            start_at=_parse_iso(arguments.get("start_at")),
            end_at=_parse_iso(arguments.get("end_at")),
            due_at=_parse_iso(arguments.get("due_at")),
            place_id=place.id if place else None,
            raw_location=arguments.get("raw_location") or (None if place else arguments.get("place_name")),
            latitude=place.latitude if place else None,
            longitude=place.longitude if place else None,
            priority=int(arguments.get("priority", 3)),
            flexibility=str(arguments.get("flexibility", "movable" if time_mode == "none" else "rigid")),
            travel_mode=str(arguments.get("travel_mode", "driving")),
            prep_buffer_minutes=int(arguments.get("prep_buffer_minutes", 10)),
            source_type="agent_chat",
            status="pending",
        )
        db.add(commitment)
        await db.flush()
        await db.refresh(commitment)
        out = CommitmentOut.model_validate(commitment)
        ctx.created_commitments.append(out)
        payload = {
            "id": commitment.id,
            "title": commitment.title,
            "time_mode": commitment.time_mode,
            "place_name": place.name if place else commitment.raw_location,
        }
        return json.dumps(payload), f"Created commitment '{commitment.title}' ({commitment.time_mode})"

    if name == "update_commitment":
        cid = str(arguments["commitment_id"])
        commitment = await db.get(Commitment, cid)
        if commitment is None:
            return json.dumps({"error": f"Commitment {cid} not found"}), "Commitment not found"
        for field_name in ("title", "status", "priority", "flexibility", "travel_mode", "prep_buffer_minutes"):
            if field_name in arguments and arguments[field_name] is not None:
                setattr(commitment, field_name, arguments[field_name])
        if arguments.get("start_at"):
            commitment.start_at = _parse_iso(arguments["start_at"])
        if arguments.get("end_at"):
            commitment.end_at = _parse_iso(arguments["end_at"])
        await db.flush()
        return json.dumps({"id": commitment.id, "status": commitment.status}), f"Updated '{commitment.title}'"

    if name == "upsert_place":
        existing = await _find_place_by_name(db, str(arguments["name"]))
        if existing is None:
            place = Place(
                name=str(arguments["name"]),
                latitude=float(arguments["latitude"]),
                longitude=float(arguments["longitude"]),
                radius_meters=float(arguments.get("radius_meters", 100.0)),
                address=arguments.get("address"),
                aliases=list(arguments.get("aliases") or []),
                wifi_ssids=list(arguments.get("wifi_ssids") or []),
            )
            db.add(place)
            await db.flush()
            return json.dumps({"id": place.id, "name": place.name}), f"Created place '{place.name}'"
        existing.latitude = float(arguments["latitude"])
        existing.longitude = float(arguments["longitude"])
        if "radius_meters" in arguments:
            existing.radius_meters = float(arguments["radius_meters"])
        if "address" in arguments:
            existing.address = arguments["address"]
        if "aliases" in arguments:
            existing.aliases = list(arguments["aliases"])
        if "wifi_ssids" in arguments:
            existing.wifi_ssids = list(arguments["wifi_ssids"])
        await db.flush()
        return json.dumps({"id": existing.id, "name": existing.name}), f"Updated place '{existing.name}'"

    if name == "set_preference":
        key = str(arguments["key"])
        val = arguments["value"]
        pref = await db.get(UserPreference, key)
        if pref is None:
            db.add(UserPreference(key=key, value_json=val, updated_at=datetime.now(UTC)))
        else:
            pref.value_json = val
            pref.updated_at = datetime.now(UTC)
        await db.flush()
        return json.dumps({"key": key, "value": val}), f"Saved preference '{key}'"

    if name == "sync_sources":
        gcal = await GoogleCalendarConnector().sync(db)
        tt = await TickTickConnector().sync(db)
        summary = (
            f"Google Calendar: {gcal.synced_count} synced ({len(gcal.errors)} err); "
            f"TickTick: {tt.synced_count} synced ({len(tt.errors)} err)."
        )
        return json.dumps({"summary": summary, "gcal_errors": gcal.errors, "ticktick_errors": tt.errors}), summary

    return json.dumps({"error": f"Unknown tool: {name}"}), f"Unknown tool {name}"
