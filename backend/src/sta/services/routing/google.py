"""Google Routes API + Geocoding API provider with heuristic fallback."""

from __future__ import annotations

import logging

import httpx

from sta.services.routing.base import GeocodeResult, RouteEstimate
from sta.services.routing.heuristic import HeuristicRoutingProvider

logger = logging.getLogger(__name__)

_GOOGLE_MODE_MAP = {
    "driving": "DRIVE",
    "walking": "WALK",
    "transit": "TRANSIT",
    "cycling": "BICYCLE",
}


class GoogleRoutesProvider:
    """Live traffic-aware ETA and geocoding via Google Maps Platform."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._fallback = HeuristicRoutingProvider()

    async def estimate_travel(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        travel_mode: str = "driving",
    ) -> RouteEstimate:
        if not self._api_key:
            return await self._fallback.estimate_travel(
                origin_lat, origin_lon, dest_lat, dest_lon, travel_mode
            )

        google_mode = _GOOGLE_MODE_MAP.get(travel_mode, "DRIVE")
        body: dict[str, object] = {
            "origin": {
                "location": {"latLng": {"latitude": origin_lat, "longitude": origin_lon}}
            },
            "destination": {
                "location": {"latLng": {"latitude": dest_lat, "longitude": dest_lon}}
            },
            "travelMode": google_mode,
        }
        if google_mode == "DRIVE":
            body["routingPreference"] = "TRAFFIC_AWARE"

        headers = {
            "X-Goog-Api-Key": self._api_key,
            "X-Goog-FieldMask": "routes.duration,routes.distanceMeters",
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    "https://routes.googleapis.com/directions/v2:computeRoutes",
                    json=body,
                    headers=headers,
                )
                resp.raise_for_status()
                data = resp.json()
            routes = data.get("routes") or []
            if not routes:
                raise ValueError("No routes returned by Google Routes API")
            route = routes[0]
            duration_raw = str(route.get("duration", "0s")).rstrip("s")
            duration_s = int(float(duration_raw))
            distance_m = float(route.get("distanceMeters", 0.0))
            return RouteEstimate(
                distance_meters=distance_m,
                duration_seconds=duration_s,
                provider="google_routes",
                traffic_aware=(google_mode == "DRIVE"),
            )
        except Exception as exc:
            logger.warning("Google Routes lookup failed, falling back to heuristic: %s", exc)
            return await self._fallback.estimate_travel(
                origin_lat, origin_lon, dest_lat, dest_lon, travel_mode
            )

    async def geocode(self, address: str) -> GeocodeResult | None:
        if not self._api_key or not address.strip():
            return None
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    "https://maps.googleapis.com/maps/api/geocode/json",
                    params={"address": address, "key": self._api_key},
                )
                resp.raise_for_status()
                data = resp.json()
            results = data.get("results") or []
            if not results:
                return None
            top = results[0]
            loc = top["geometry"]["location"]
            return GeocodeResult(
                formatted_address=top.get("formatted_address", address),
                latitude=float(loc["lat"]),
                longitude=float(loc["lng"]),
                provider="google_geocoding",
            )
        except Exception as exc:
            logger.warning("Google Geocoding lookup failed for %r: %s", address, exc)
            return None
