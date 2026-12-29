"""Space-Time Engine: departure planning, transit conflict detection, and arrival alerts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, asc, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.config import get_settings
from sta.models import AlertRecord, Commitment, Place, UserLocationState
from sta.schemas import (
    CommitmentOut,
    ConflictItemOut,
    DeparturePlanOut,
    ScheduleOverviewOut,
    UserLocationStateOut,
)
from sta.services.location_fusion import ensure_utc
from sta.services.routing import RoutingProvider, get_routing_provider, haversine_meters


def resolve_commitment_coords(commitment: Commitment) -> tuple[float, float, str] | None:
    """Return (lat, lon, label) for a commitment if it has a physical location."""
    if commitment.is_virtual:
        return None
    if commitment.place is not None:
        return (commitment.place.latitude, commitment.place.longitude, commitment.place.name)
    if commitment.latitude is not None and commitment.longitude is not None:
        return (
            commitment.latitude,
            commitment.longitude,
            commitment.raw_location or commitment.title,
        )
    return None


async def compute_departure_plans(
    db: AsyncSession,
    now: datetime | None = None,
    window_hours: int = 24,
    routing: RoutingProvider | None = None,
) -> list[DeparturePlanOut]:
    """Compute live ETA and leave-by timing for upcoming physical fixed commitments."""
    now_utc = ensure_utc(now) or datetime.now(UTC)
    router = routing or get_routing_provider()

    loc_state = await db.get(UserLocationState, "current")
    if loc_state is None:
        return []

    horizon = now_utc + timedelta(hours=window_hours)
    result = await db.execute(
        select(Commitment)
        .where(
            and_(
                Commitment.status.in_(["pending", "in_progress"]),
                Commitment.time_mode == "fixed",
                Commitment.start_at.is_not(None),
                Commitment.start_at >= now_utc - timedelta(minutes=15),
                Commitment.start_at <= horizon,
            )
        )
        .order_by(asc(Commitment.start_at))
    )
    commitments = list(result.scalars().all())

    plans: list[DeparturePlanOut] = []
    for item in commitments:
        coords = resolve_commitment_coords(item)
        if coords is None:
            continue
        dest_lat, dest_lon, dest_name = coords
        start_at = ensure_utc(item.start_at)
        assert start_at is not None

        straight_m = haversine_meters(loc_state.latitude, loc_state.longitude, dest_lat, dest_lon)
        at_place = (
            (item.place_id is not None and loc_state.current_place_id == item.place_id)
            or straight_m <= (item.place.radius_meters if item.place else 85.0)
        )

        if at_place:
            leave_by = start_at
            plans.append(
                DeparturePlanOut(
                    commitment=CommitmentOut.model_validate(item),
                    destination_name=dest_name,
                    destination_lat=dest_lat,
                    destination_lon=dest_lon,
                    distance_meters=round(straight_m, 1),
                    travel_seconds=0,
                    prep_buffer_minutes=item.prep_buffer_minutes,
                    leave_by=leave_by,
                    minutes_until_leave=int((leave_by - now_utc).total_seconds() // 60),
                    urgency="at_destination",
                    routing_provider="local_proximity",
                    traffic_aware=False,
                )
            )
            continue

        estimate = await router.estimate_travel(
            origin_lat=loc_state.latitude,
            origin_lon=loc_state.longitude,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            travel_mode=item.travel_mode,
        )

        leave_by = start_at - timedelta(
            seconds=estimate.duration_seconds,
            minutes=item.prep_buffer_minutes,
        )
        minutes_until_leave = int(round((leave_by - now_utc).total_seconds() / 60.0))

        if minutes_until_leave < -2:
            urgency = (
                "leave_now"
                if loc_state.motion_state in {"automotive", "walking", "cycling"}
                else "running_late"
            )
        elif minutes_until_leave <= 5:
            urgency = "leave_now"
        elif minutes_until_leave <= 30:
            urgency = "heads_up"
        else:
            urgency = "on_track"

        plans.append(
            DeparturePlanOut(
                commitment=CommitmentOut.model_validate(item),
                destination_name=dest_name,
                destination_lat=dest_lat,
                destination_lon=dest_lon,
                distance_meters=estimate.distance_meters,
                travel_seconds=estimate.duration_seconds,
                prep_buffer_minutes=item.prep_buffer_minutes,
                leave_by=leave_by,
                minutes_until_leave=minutes_until_leave,
                urgency=urgency,
                routing_provider=estimate.provider,
                traffic_aware=estimate.traffic_aware,
            )
        )

    return plans


async def detect_conflicts(
    db: AsyncSession,
    now: datetime | None = None,
    window_hours: int = 72,
    routing: RoutingProvider | None = None,
) -> list[ConflictItemOut]:
    """Detect both direct time overlaps and space-time transit infeasibility."""
    now_utc = ensure_utc(now) or datetime.now(UTC)
    router = routing or get_routing_provider()
    horizon = now_utc + timedelta(hours=window_hours)

    result = await db.execute(
        select(Commitment)
        .where(
            and_(
                Commitment.status.in_(["pending", "in_progress"]),
                Commitment.time_mode == "fixed",
                Commitment.start_at.is_not(None),
                Commitment.start_at >= now_utc - timedelta(hours=1),
                Commitment.start_at <= horizon,
            )
        )
        .order_by(asc(Commitment.start_at))
    )
    items = list(result.scalars().all())
    conflicts: list[ConflictItemOut] = []

    for i in range(len(items) - 1):
        first = items[i]
        second = items[i + 1]
        first_start = ensure_utc(first.start_at)
        second_start = ensure_utc(second.start_at)
        if first_start is None or second_start is None:
            continue
        first_end = ensure_utc(first.end_at) or (first_start + timedelta(minutes=60))

        gap_minutes = int(round((second_start - first_end).total_seconds() / 60.0))

        # 1. Direct time overlap
        if gap_minutes < 0:
            shortfall = abs(gap_minutes)
            conflicts.append(
                ConflictItemOut(
                    conflict_type="time_overlap",
                    severity="critical",
                    first_commitment=CommitmentOut.model_validate(first),
                    second_commitment=CommitmentOut.model_validate(second),
                    available_gap_minutes=gap_minutes,
                    required_travel_minutes=0,
                    shortfall_minutes=shortfall,
                    summary=(
                        f"'{first.title}' overlaps '{second.title}' by {shortfall} min."
                    ),
                )
            )
            continue

        # 2. Space-time transit conflict (both commitments have distinct physical locations)
        c1 = resolve_commitment_coords(first)
        c2 = resolve_commitment_coords(second)
        if c1 is None or c2 is None:
            continue

        dist = haversine_meters(c1[0], c1[1], c2[0], c2[1])
        if dist < 80.0:
            continue

        estimate = await router.estimate_travel(
            origin_lat=c1[0],
            origin_lon=c1[1],
            dest_lat=c2[0],
            dest_lon=c2[1],
            travel_mode=second.travel_mode,
        )
        travel_min = int((estimate.duration_seconds + 59) // 60)
        required_min = travel_min + second.prep_buffer_minutes
        if required_min > gap_minutes:
            shortfall = required_min - gap_minutes
            conflicts.append(
                ConflictItemOut(
                    conflict_type="transit_infeasible",
                    severity="critical" if shortfall >= 10 else "warning",
                    first_commitment=CommitmentOut.model_validate(first),
                    second_commitment=CommitmentOut.model_validate(second),
                    available_gap_minutes=gap_minutes,
                    required_travel_minutes=required_min,
                    shortfall_minutes=shortfall,
                    summary=(
                        f"Only {gap_minutes}m between '{first.title}' ({c1[2]}) and "
                        f"'{second.title}' ({c2[2]}), but travel + prep needs ~{required_min}m "
                        f"({shortfall}m short)."
                    ),
                )
            )

    return conflicts


async def evaluate_arrival_alerts(
    db: AsyncSession,
    place: Place,
    now: datetime | None = None,
) -> list[AlertRecord]:
    """Trigger contextual notifications for space-only commitments at a newly entered Place."""
    now_utc = ensure_utc(now) or datetime.now(UTC)
    settings = get_settings()

    result = await db.execute(
        select(Commitment)
        .where(
            and_(
                Commitment.place_id == place.id,
                Commitment.time_mode == "none",
                Commitment.status == "pending",
            )
        )
        .order_by(desc(Commitment.priority), asc(Commitment.created_at))
    )
    space_tasks = list(result.scalars().all())
    if not space_tasks:
        return []

    # Check cooldown window to avoid spamming on GPS boundary flicker
    cooldown_since = now_utc - timedelta(minutes=settings.sta_arrival_cooldown_minutes)
    recent_alert = await db.execute(
        select(AlertRecord)
        .where(
            and_(
                AlertRecord.alert_type == "arrival_space_only",
                AlertRecord.place_id == place.id,
                AlertRecord.created_at >= cooldown_since,
            )
        )
        .limit(1)
    )
    if recent_alert.scalar_one_or_none() is not None:
        return []

    titles = [t.title for t in space_tasks[:4]]
    extra = len(space_tasks) - len(titles)
    bullet_text = ", ".join(titles) + (f" (+{extra} more)" if extra > 0 else "")

    bucket = int(now_utc.timestamp() // max(60, settings.sta_arrival_cooldown_minutes * 60))
    dedupe_key = f"arrival:{place.id}:{bucket}"

    existing = await db.execute(select(AlertRecord).where(AlertRecord.dedupe_key == dedupe_key))
    if existing.scalar_one_or_none() is not None:
        return []

    alert = AlertRecord(
        alert_type="arrival_space_only",
        place_id=place.id,
        urgency="active",
        title=f"You're at {place.name}",
        body=f"{len(space_tasks)} untimed item(s) here: {bullet_text}",
        payload_json={
            "place_id": place.id,
            "place_name": place.name,
            "commitment_ids": [t.id for t in space_tasks],
        },
        dedupe_key=dedupe_key,
        delivered=False,
        created_at=now_utc,
    )
    db.add(alert)
    await db.flush()
    return [alert]


async def evaluate_departure_alerts(
    db: AsyncSession,
    now: datetime | None = None,
    routing: RoutingProvider | None = None,
) -> list[AlertRecord]:
    """Emit deduplicated heads-up, leave-now, and running-late alerts."""
    now_utc = ensure_utc(now) or datetime.now(UTC)
    plans = await compute_departure_plans(db, now=now_utc, window_hours=12, routing=routing)

    created: list[AlertRecord] = []
    for plan in plans:
        if plan.urgency not in {"heads_up", "leave_now", "running_late"}:
            continue

        dedupe_key = f"departure:{plan.commitment.id}:{plan.urgency}"
        existing = await db.execute(select(AlertRecord).where(AlertRecord.dedupe_key == dedupe_key))
        if existing.scalar_one_or_none() is not None:
            continue

        travel_min = max(1, int(round(plan.travel_seconds / 60.0)))
        if plan.urgency == "heads_up":
            title = f"Heads up: {plan.commitment.title}"
            body = (
                f"Leave in ~{max(1, plan.minutes_until_leave)} min for {plan.destination_name} "
                f"(~{travel_min} min {plan.commitment.travel_mode})."
            )
            urgency = "passive"
        elif plan.urgency == "leave_now":
            title = f"Time to move: {plan.commitment.title}"
            body = (
                f"Head to {plan.destination_name} now (~{travel_min} min "
                f"{plan.commitment.travel_mode})."
            )
            urgency = "time_sensitive"
        else:
            late_by = abs(plan.minutes_until_leave)
            title = f"Running late: {plan.commitment.title}"
            body = (
                f"You're ~{late_by} min past leave-by for {plan.destination_name}. "
                f"Tap to ask STA to notify or reschedule."
            )
            urgency = "time_sensitive"

        alert = AlertRecord(
            alert_type=plan.urgency,
            commitment_id=plan.commitment.id,
            place_id=plan.commitment.place_id,
            urgency=urgency,
            title=title,
            body=body,
            payload_json={
                "commitment_id": plan.commitment.id,
                "destination_name": plan.destination_name,
                "travel_seconds": plan.travel_seconds,
                "leave_by": plan.leave_by.isoformat(),
            },
            dedupe_key=dedupe_key,
            delivered=False,
            created_at=now_utc,
        )
        db.add(alert)
        created.append(alert)

    if created:
        await db.flush()
    return created


async def build_schedule_overview(
    db: AsyncSession,
    now: datetime | None = None,
    window_hours: int = 72,
    routing: RoutingProvider | None = None,
) -> ScheduleOverviewOut:
    """Assemble the consolidated Space-Time view for mobile UI and the STA agent."""
    now_utc = ensure_utc(now) or datetime.now(UTC)
    loc_state = await db.get(UserLocationState, "current")

    departure_plans = await compute_departure_plans(
        db, now=now_utc, window_hours=min(window_hours, 48), routing=routing
    )
    conflicts = await detect_conflicts(
        db, now=now_utc, window_hours=window_hours, routing=routing
    )

    horizon = now_utc + timedelta(hours=window_hours)
    upcoming_res = await db.execute(
        select(Commitment)
        .where(
            and_(
                Commitment.status.in_(["pending", "in_progress"]),
                Commitment.time_mode.in_(["fixed", "deadline"]),
                (Commitment.start_at >= now_utc - timedelta(hours=1))
                | (Commitment.due_at >= now_utc - timedelta(hours=1)),
            )
        )
        .order_by(asc(Commitment.start_at), asc(Commitment.due_at))
    )
    upcoming = [
        c
        for c in upcoming_res.scalars().all()
        if (ensure_utc(c.start_at) or ensure_utc(c.due_at) or horizon) <= horizon
    ]

    space_only_res = await db.execute(
        select(Commitment)
        .where(
            and_(
                Commitment.status == "pending",
                Commitment.time_mode == "none",
            )
        )
        .order_by(desc(Commitment.priority), asc(Commitment.created_at))
    )
    space_only = list(space_only_res.scalars().all())

    current_place_items = (
        [c for c in space_only if c.place_id == loc_state.current_place_id]
        if (loc_state and loc_state.current_place_id)
        else []
    )

    next_dep = next(
        (p for p in departure_plans if p.urgency != "at_destination"),
        departure_plans[0] if departure_plans else None,
    )

    return ScheduleOverviewOut(
        generated_at=now_utc,
        location=UserLocationStateOut.model_validate(loc_state) if loc_state else None,
        next_departure=next_dep,
        departure_plans=departure_plans,
        upcoming_commitments=[CommitmentOut.model_validate(c) for c in upcoming],
        space_only_commitments=[CommitmentOut.model_validate(c) for c in space_only],
        current_place_commitments=[CommitmentOut.model_validate(c) for c in current_place_items],
        conflicts=conflicts,
    )
