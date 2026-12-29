"""Multi-source geophysical location fusion & place-transition detection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.models import LocationSample, Place, UserLocationState
from sta.schemas import LocationSampleIn
from sta.services.routing import haversine_meters

# Source reliability multipliers (higher = more trustworthy when recency is similar)
_SOURCE_WEIGHTS: dict[str, float] = {
    "ios_geofence": 1.35,
    "ios_gps": 1.20,
    "ios_visit": 1.15,
    "manual": 1.25,
    "home_assistant": 1.10,
    "owntracks": 1.00,
    "ios_significant": 0.85,
    "webhook": 0.90,
}


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


@dataclass(slots=True)
class FusionOutcome:
    ingested_count: int
    state: UserLocationState
    arrived_place: Place | None
    departed_place: Place | None


def _sample_score(sample: LocationSample, now: datetime) -> float:
    recorded = ensure_utc(sample.recorded_at) or now
    age_s = max(0.0, (now - recorded).total_seconds())
    recency_factor = 1.0 / (1.0 + age_s / 180.0)
    accuracy_factor = 1.0 / (1.0 + max(sample.accuracy_meters, 5.0) / 50.0)
    source_weight = _SOURCE_WEIGHTS.get(sample.source, 0.9)
    return recency_factor * accuracy_factor * source_weight


def _resolve_place(
    lat: float,
    lon: float,
    accuracy_m: float,
    wifi_ssid: str | None,
    place_hint_id: str | None,
    event_type: str | None,
    places: list[Place],
) -> Place | None:
    """Infer whether the user is currently at one of their designated Places."""
    if not places:
        return None

    # 1. Explicit geofence enter / arrival hint
    if place_hint_id and event_type != "geofence_exit":
        for place in places:
            if place.id == place_hint_id:
                return place

    # 2. Wi-Fi SSID match (very strong indoor signal)
    if wifi_ssid:
        ssid_lower = wifi_ssid.strip().lower()
        for place in places:
            if any(s.strip().lower() == ssid_lower for s in (place.wifi_ssids or [])):
                return place

    # 3. Distance within designated Place radius (+ small GPS accuracy tolerance up to 40m)
    tolerance = min(max(accuracy_m * 0.5, 0.0), 40.0)
    best_place: Place | None = None
    best_distance = float("inf")
    for place in places:
        if place_hint_id == place.id and event_type == "geofence_exit":
            continue
        dist = haversine_meters(lat, lon, place.latitude, place.longitude)
        if dist <= (place.radius_meters + tolerance) and dist < best_distance:
            best_distance = dist
            best_place = place

    return best_place


async def ingest_location_samples(
    db: AsyncSession,
    samples_in: list[LocationSampleIn],
    now: datetime | None = None,
) -> FusionOutcome:
    """Persist incoming location samples, fuse multi-source state, and detect place transitions."""
    now_utc = ensure_utc(now) or datetime.now(UTC)

    created_samples: list[LocationSample] = []
    for item in samples_in:
        rec_at = ensure_utc(item.recorded_at) or now_utc
        sample = LocationSample(
            source=item.source,
            device_id=item.device_id,
            latitude=item.latitude,
            longitude=item.longitude,
            accuracy_meters=item.accuracy_meters,
            altitude_meters=item.altitude_meters,
            speed_mps=item.speed_mps,
            heading_deg=item.heading_deg,
            motion_state=item.motion_state or "unknown",
            wifi_ssid=item.wifi_ssid,
            battery_level=item.battery_level,
            event_type=item.event_type,
            place_hint_id=item.place_hint_id,
            recorded_at=rec_at,
            received_at=now_utc,
        )
        db.add(sample)
        created_samples.append(sample)

    await db.flush()

    # Load recent samples (last 10 minutes) across all sources to fuse
    window_start = now_utc - timedelta(minutes=10)
    recent_result = await db.execute(
        select(LocationSample)
        .where(LocationSample.recorded_at >= window_start)
        .order_by(desc(LocationSample.recorded_at))
        .limit(50)
    )
    recent_samples = list(recent_result.scalars().all())
    if not recent_samples:
        recent_samples = created_samples

    # Pick highest-scoring primary sample and compute accuracy-weighted coordinates
    scored = sorted(
        recent_samples,
        key=lambda s: _sample_score(s, now_utc),
        reverse=True,
    )
    primary = scored[0]

    # Blend top 3 fresh samples that are reasonably close (< 300m) to reduce GPS jitter
    cluster = [primary]
    for candidate in scored[1:5]:
        if haversine_meters(
            primary.latitude, primary.longitude, candidate.latitude, candidate.longitude
        ) <= 300.0:
            cluster.append(candidate)

    total_w = sum(_sample_score(s, now_utc) for s in cluster)
    if total_w > 0:
        fused_lat = sum(s.latitude * _sample_score(s, now_utc) for s in cluster) / total_w
        fused_lon = sum(s.longitude * _sample_score(s, now_utc) for s in cluster) / total_w
        fused_acc = min(s.accuracy_meters for s in cluster)
    else:
        fused_lat = primary.latitude
        fused_lon = primary.longitude
        fused_acc = primary.accuracy_meters

    # Prefer the most recent explicit motion_state, wifi_ssid, and geofence event
    newest = max(recent_samples, key=lambda s: ensure_utc(s.recorded_at) or now_utc)
    motion_state = next(
        (s.motion_state for s in scored if s.motion_state and s.motion_state != "unknown"),
        "unknown",
    )
    wifi_ssid = next((s.wifi_ssid for s in scored if s.wifi_ssid), None)

    places = list((await db.execute(select(Place))).scalars().all())
    inferred_place = _resolve_place(
        lat=fused_lat,
        lon=fused_lon,
        accuracy_m=fused_acc,
        wifi_ssid=wifi_ssid,
        place_hint_id=newest.place_hint_id,
        event_type=newest.event_type,
        places=places,
    )

    state = await db.get(UserLocationState, "current")
    previous_place_id = state.current_place_id if state else None
    previous_place = (
        next((p for p in places if p.id == previous_place_id), None)
        if previous_place_id
        else None
    )

    arrived_place: Place | None = None
    departed_place: Place | None = None
    new_place_id = inferred_place.id if inferred_place else None

    if new_place_id != previous_place_id:
        if previous_place is not None:
            departed_place = previous_place
        if inferred_place is not None:
            arrived_place = inferred_place

    if state is None:
        state = UserLocationState(
            id="current",
            latitude=fused_lat,
            longitude=fused_lon,
            accuracy_meters=fused_acc,
            motion_state=motion_state,
            speed_mps=primary.speed_mps,
            heading_deg=primary.heading_deg,
            current_place_id=new_place_id,
            current_place_entered_at=now_utc if inferred_place else None,
            primary_source=primary.source,
            updated_at=now_utc,
        )
        db.add(state)
    else:
        state.latitude = fused_lat
        state.longitude = fused_lon
        state.accuracy_meters = fused_acc
        state.motion_state = motion_state
        state.speed_mps = primary.speed_mps
        state.heading_deg = primary.heading_deg
        if new_place_id != previous_place_id:
            state.current_place_id = new_place_id
            state.current_place_entered_at = now_utc if inferred_place else None
        state.primary_source = primary.source
        state.updated_at = now_utc

    await db.flush()
    await db.refresh(state)

    return FusionOutcome(
        ingested_count=len(created_samples),
        state=state,
        arrived_place=arrived_place,
        departed_place=departed_place,
    )
