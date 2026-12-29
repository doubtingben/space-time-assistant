"""End-to-end API tests covering auth, places, commitments, OwnTracks, and STA agent."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_and_auth_enforcement(api_client: AsyncClient) -> None:
    health = await api_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    unauth = await api_client.get("/v1/places", headers={"Authorization": ""})
    assert unauth.status_code == 401


@pytest.mark.asyncio
async def test_full_space_time_flow_and_agent_chat(api_client: AsyncClient) -> None:
    # 1. Create a designated Place
    place_resp = await api_client.post(
        "/v1/places",
        json={
            "name": "Hardware Store",
            "aliases": ["hardware", "home depot"],
            "latitude": 37.7749,
            "longitude": -122.4194,
            "radius_meters": 150.0,
        },
    )
    assert place_resp.status_code == 201
    place = place_resp.json()

    # 2. Ask the STA agent via chat to add an untimed space-only reminder at Hardware Store
    chat_create = await api_client.post(
        "/v1/chat",
        json={"message": "Remind me at Hardware Store to buy wood glue and 2-inch screws"},
    )
    assert chat_create.status_code == 200
    chat_data = chat_create.json()
    assert len(chat_data["created_commitments"]) == 1
    assert chat_data["created_commitments"][0]["time_mode"] == "none"
    assert chat_data["created_commitments"][0]["place_id"] == place["id"]

    # 3. Also schedule a fixed event across town
    start = (datetime.now(UTC) + timedelta(minutes=45)).isoformat()
    end = (datetime.now(UTC) + timedelta(minutes=105)).isoformat()
    ev_resp = await api_client.post(
        "/v1/commitments",
        json={
            "title": "Dinner Reservation",
            "time_mode": "fixed",
            "start_at": start,
            "end_at": end,
            "raw_location": "Mission District",
            "latitude": 37.7599,
            "longitude": -122.4148,
            "travel_mode": "driving",
            "prep_buffer_minutes": 10,
        },
    )
    assert ev_resp.status_code == 201

    # 4. Ingest an OwnTracks webhook showing arrival at Hardware Store
    ot_resp = await api_client.post(
        "/v1/location/webhooks/owntracks",
        json={
            "_type": "location",
            "lat": 37.7749,
            "lon": -122.4194,
            "acc": 15,
            "batt": 88,
            "tid": "bw",
        },
    )
    assert ot_resp.status_code == 200
    assert ot_resp.json() == []

    # 5. Schedule overview should show current place, local untimed errand, and next departure!
    overview_resp = await api_client.get("/v1/schedule/overview")
    assert overview_resp.status_code == 200
    overview = overview_resp.json()
    assert overview["location"]["current_place"]["name"] == "Hardware Store"
    assert len(overview["current_place_commitments"]) == 1
    assert overview["next_departure"]["commitment"]["title"] == "Dinner Reservation"

    # 6. Arrival alert was recorded in outbox
    alerts_resp = await api_client.get("/v1/alerts")
    assert alerts_resp.status_code == 200
    alerts = alerts_resp.json()
    assert any(a["alert_type"] == "arrival_space_only" for a in alerts)

    # 7. Ask STA to run a planning session via chat
    plan_resp = await api_client.post(
        "/v1/chat",
        json={"message": "Plan my next few hours and check for conflicts"},
    )
    assert plan_resp.status_code == 200
    assert "Dinner Reservation" in plan_resp.json()["reply"]
