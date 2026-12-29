"""Event source connectors registry."""

from sta.services.connectors.base import EventSourceConnector, SyncOutcome, match_place_in_text
from sta.services.connectors.google_calendar import GoogleCalendarConnector
from sta.services.connectors.ticktick import TickTickConnector

__all__ = [
    "EventSourceConnector",
    "GoogleCalendarConnector",
    "SyncOutcome",
    "TickTickConnector",
    "match_place_in_text",
]
