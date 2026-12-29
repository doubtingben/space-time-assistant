"""Routing provider factory."""

from sta.config import Settings, get_settings
from sta.services.routing.base import (
    GeocodeResult,
    RouteEstimate,
    RoutingProvider,
    haversine_meters,
)
from sta.services.routing.google import GoogleRoutesProvider
from sta.services.routing.heuristic import HeuristicRoutingProvider


def get_routing_provider(settings: Settings | None = None) -> RoutingProvider:
    cfg = settings or get_settings()
    if cfg.sta_routing_provider == "google" and cfg.google_maps_api_key:
        return GoogleRoutesProvider(cfg.google_maps_api_key)
    return HeuristicRoutingProvider()


__all__ = [
    "GeocodeResult",
    "GoogleRoutesProvider",
    "HeuristicRoutingProvider",
    "RouteEstimate",
    "RoutingProvider",
    "get_routing_provider",
    "haversine_meters",
]
