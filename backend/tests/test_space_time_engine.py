"""Unit tests for location fusion, departure calculation, conflicts, and connectors."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from sta.models import Commitment, Place
from sta.schemas import LocationSampleIn
from sta.services.connectors import GoogleCalendarConnector, SyncOutcome, TickTickConnector
from sta.services.location_fusion import ingest_location_samples
from sta.services.space_time_engine import (
    compute_departure_plans,
    detect_conflicts,
    evaluate_arrival_alerts,
    evaluate_departure_alerts,
)


@pytest.mark.asyncio
async def test_multi_source_fusion_and_space_only_arrival_alert(db_session: AsyncSession) -> None:
    grocery = Place(
        name="Trader Joe's",
        aliases=["grocery", "tjs"],
        latitude=40.7420,
        longitude=-73.9920,
        radius_meters=120.0,
        wifi_ssids=["TJ-Guest"],
    )
    db_session.add(grocery)
    await db_session.flush()

    # Add an untimed space-only errand at Trader Joe's
    errand = Commitment(
        title="Pick up oat milk and eggs",
        time_mode="none",
        place_id=grocery.id,
        latitude=grocery.latitude,
        longitude=grocery.longitude,
        priority=4,
        source_type="ticktick",
    )
    db_session.add(errand)
    await db_session.commit()

    now = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)

    # First ping: far away
    far = await ingest_location_samples(
        db_session,
        [
            LocationSampleIn(
                source="ios_gps",
                latitude=40.7100,
                longitude=-74.0050,
                accuracy_meters=15.0,
                motion_state="automotive",
                recorded_at=now - timedelta(minutes=20),
            )
        ],
        now=now - timedelta(minutes=20),
    )
    assert far.arrived_place is None
    assert far.state.current_place_id is None

    # Arrive at Trader Joe's via two fused sources (GPS + Wi-Fi SSID)
    arrived = await ingest_location_samples(
        db_session,
        [
            LocationSampleIn(
                source="ios_gps",
                latitude=40.7421,
                longitude=-73.9921,
                accuracy_meters=12.0,
                motion_state="walking",
                wifi_ssid="TJ-Guest",
                recorded_at=now,
            ),
            LocationSampleIn(
                source="owntracks",
                latitude=40.7420,
                longitude=-73.9919,
                accuracy_meters=25.0,
                recorded_at=now - timedelta(seconds=10),
            ),
        ],
        now=now,
    )
    assert arrived.arrived_place is not None
    assert arrived.arrived_place.id == grocery.id
    assert arrived.state.current_place_id == grocery.id

    # Arrival triggers a space-only alert once (cooldown suppresses duplicate)
    alerts_first = await evaluate_arrival_alerts(db_session, arrived.arrived_place, now=now)
    assert len(alerts_first) == 1
    assert "oat milk" in alerts_first[0].body.lower()

    alerts_second = await evaluate_arrival_alerts(
        db_session, arrived.arrived_place, now=now + timedelta(minutes=5)
    )
    assert len(alerts_second) == 0


@pytest.mark.asyncio
async def test_departure_plan_and_running_late_alert(db_session: AsyncSession) -> None:
    office = Place(
        name="Downtown Office",
        latitude=40.7580,
        longitude=-73.9855,
        radius_meters=100.0,
    )
    db_session.add(office)
    await db_session.flush()

    now = datetime(2026, 12, 15, 13, 45, tzinfo=UTC)

    # User is stationary ~15 km away (~25-30 min driving)
    await ingest_location_samples(
        db_session,
        [
            LocationSampleIn(
                source="ios_gps",
                latitude=40.6500,
                longitude=-73.9500,
                accuracy_meters=10.0,
                motion_state="stationary",
                recorded_at=now,
            )
        ],
        now=now,
    )

    # Event starts in 15 minutes — already past leave-by!
    meeting = Commitment(
        title="Client Demo",
        time_mode="fixed",
        start_at=now + timedelta(minutes=15),
        end_at=now + timedelta(minutes=75),
        place_id=office.id,
        latitude=office.latitude,
        longitude=office.longitude,
        prep_buffer_minutes=10,
        travel_mode="driving",
    )
    db_session.add(meeting)
    await db_session.commit()

    plans = await compute_departure_plans(db_session, now=now)
    assert len(plans) == 1
    assert plans[0].urgency == "running_late"
    assert plans[0].minutes_until_leave < 0

    alerts = await evaluate_departure_alerts(db_session, now=now)
    assert len(alerts) == 1
    assert alerts[0].alert_type == "running_late"
    assert alerts[0].urgency == "time_sensitive"


@pytest.mark.asyncio
async def test_detect_time_overlap_and_transit_infeasibility(db_session: AsyncSession) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

    # Event A in Brooklyn 12:00-13:00
    a = Commitment(
        title="Brooklyn Lunch",
        time_mode="fixed",
        start_at=now + timedelta(hours=2),
        end_at=now + timedelta(hours=3),
        raw_location="Brooklyn",
        latitude=40.6782,
        longitude=-73.9442,
        prep_buffer_minutes=5,
        travel_mode="driving",
    )
    # Event B in Midtown Manhattan 13:10-14:00 (only 10 min gap, but ~20+ min travel + 10 min prep)
    b = Commitment(
        title="Midtown Dentist",
        time_mode="fixed",
        start_at=now + timedelta(hours=3, minutes=10),
        end_at=now + timedelta(hours=4),
        raw_location="Midtown",
        latitude=40.7580,
        longitude=-73.9855,
        prep_buffer_minutes=10,
        travel_mode="driving",
    )
    # Event C directly overlaps Event B (13:30-14:30)
    c = Commitment(
        title="Design Review",
        time_mode="fixed",
        start_at=now + timedelta(hours=3, minutes=30),
        end_at=now + timedelta(hours=4, minutes=30),
        is_virtual=True,
    )
    db_session.add_all([a, b, c])
    await db_session.commit()

    conflicts = await detect_conflicts(db_session, now=now)
    kinds = {cf.conflict_type for cf in conflicts}
    assert "transit_infeasible" in kinds
    assert "time_overlap" in kinds


@pytest.mark.asyncio
async def test_connector_mapping_gcal_and_ticktick(db_session: AsyncSession) -> None:
    home = Place(
        name="Home",
        aliases=["house"],
        latitude=40.7306,
        longitude=-73.9352,
        radius_meters=80.0,
    )
    db_session.add(home)
    await db_session.commit()

    gcal = GoogleCalendarConnector()
    gcal_outcome = SyncOutcome(provider="google_calendar")
    await gcal._upsert_event(
        db_session,
        {
            "id": "gcal-evt-1",
            "summary": "Plumber Visit",
            "location": "Home",
            "start": {"dateTime": "2026-12-16T14:00:00Z"},
            "end": {"dateTime": "2026-12-16T15:00:00Z"},
        },
        gcal_outcome,
    )
    assert gcal_outcome.created_count == 1

    tt = TickTickConnector()
    tt_outcome = SyncOutcome(provider="ticktick")
    await tt._upsert_task(
        db_session,
        {
            "id": "tt-task-1",
            "title": "Water plants",
            "tags": ["home"],
            "priority": 3,
            "status": 0,
        },
        project_name="Inbox",
        outcome=tt_outcome,
    )
    await db_session.commit()
    assert tt_outcome.created_count == 1
