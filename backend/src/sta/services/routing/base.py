"""Pluggable routing & geocoding interfaces and geospatial utilities."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in meters between two WGS84 coordinates."""
    earth_radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return earth_radius_m * c


@dataclass(slots=True)
class RouteEstimate:
    distance_meters: float
    duration_seconds: int
    provider: str
    traffic_aware: bool = False


@dataclass(slots=True)
class GeocodeResult:
    formatted_address: str
    latitude: float
    longitude: float
    provider: str


class RoutingProvider(Protocol):
    async def estimate_travel(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        travel_mode: str = "driving",
    ) -> RouteEstimate: ...

    async def geocode(self, address: str) -> GeocodeResult | None: ...
