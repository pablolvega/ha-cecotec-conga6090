"""Cliente asíncrono para la Cecotec Conga 6090 (nube 3irobotix)."""
from __future__ import annotations

from .client import (
    EVENT_AUTH,
    EVENT_CONNECTED,
    EVENT_DISCONNECTED,
    EVENT_KICKED,
    EVENT_MAP,
    EVENT_POSE,
    EVENT_PUSH,
    EVENT_SAVED_MAPS,
    EVENT_STATUS,
    CongaClient,
)
from .exceptions import (
    CongaApiError,
    CongaAuthError,
    CongaConnectionError,
    CongaError,
    CongaRobotError,
    CongaTimeoutError,
)
from .mapdata import MapView, Pose, RobotMap, Room, card_attributes, parse_frame
from .models import CleaningRecord, Device, RobotStatus

__version__ = "0.1.2"

__all__ = [
    "CleaningRecord",
    "CongaApiError",
    "CongaAuthError",
    "CongaClient",
    "CongaConnectionError",
    "CongaError",
    "CongaRobotError",
    "CongaTimeoutError",
    "Device",
    "EVENT_AUTH",
    "EVENT_CONNECTED",
    "EVENT_DISCONNECTED",
    "EVENT_KICKED",
    "EVENT_MAP",
    "EVENT_POSE",
    "EVENT_PUSH",
    "EVENT_SAVED_MAPS",
    "EVENT_STATUS",
    "MapView",
    "Pose",
    "RobotMap",
    "RobotStatus",
    "Room",
    "card_attributes",
    "parse_frame",
]
