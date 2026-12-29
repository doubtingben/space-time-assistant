"""Zero-key heuristic routing provider (also used as offline fallback and in tests)."""

from __future__ import annotations

from sta.services.routing.base import GeocodeResult, RouteEstimate, haversine_meters

# Conservative urban average speeds (meters per second) and road-circuity multiplier
_MODE_PROFILES: dict[str, tuple[float, float, int]] = {
    # mode: (speed_mps, road_factor, fixed_overhead_seconds)
    "driving": (11.5, 1.30, 120),   # ~41 km/h + 2m parking/start
    "transit": (6.7, 1.35, 360),    # ~24 km/h + 6m wait/transfer
    "cycling": (4.5, 1.25, 60),     # ~16 km/h
    "walking": (1.35, 1.20, 0),     # ~4.9 km/h
}


class HeuristicRoutingProvider:
    """Fast local ETA estimator using Haversine distance and travel-mode profiles."""

    async def estimate_travel(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        travel_mode: str = "driving",
    ) -> RouteEstimate:
        straight_m = haversine_meters(origin_lat, origin_lon, dest_lat, dest_lon)
        if straight_m < 40.0:
            return RouteEstimate(
                distance_meters=straight_m,
                duration_seconds=0,
                provider="heuristic",
                traffic_aware=False,
            )

        speed_mps, road_factor, overhead_s = _MODE_PROFILES.get(
            travel_mode, _MODE_PROFILES["driving"]
        )
        effective_dist = straight_m * road_factor
        duration_s = int(round(effective_dist / speed_mps)) + overhead_s
        return RouteEstimate(
            distance_meters=round(effective_dist, 1),
            duration_seconds=max(60, duration_s),
            provider="heuristic",
            traffic_aware=False,
        )

    async def geocode(self, address: str) -> GeocodeResult | None:
        # Heuristic provider does not perform external geocoding lookups.
        return None
