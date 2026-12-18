"""Cliente asíncrono para la Cecotec Conga 6090 (nube 3irobotix)."""
from __future__ import annotations

from .client import (
    EVENT_AUTH,
    EVENT_CONNECTED,
    EVENT_DISCONNECTED,
    EVENT_KICKED,
    EVENT_MAP,
    EVENT_POSE,
    EVENT_PLANS,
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
from .faults import PROBLEM_KEYS, STATUS_KEYS, Fault, describe_fault
from .mapdata import MapView, Pose, RobotMap, Room, card_attributes, parse_frame
from .models import (
    NORMAL_FAULT_CODES,
    CleaningPlan,
    CleaningRecord,
    Device,
    PlanRoom,
    RobotStatus,
    weekday_mask,
)

__version__ = "0.1.5"

__all__ = [
    "Fault",
    "PROBLEM_KEYS",
    "STATUS_KEYS",
    "describe_fault",
    "CleaningPlan",
    "CleaningRecord",
    "NORMAL_FAULT_CODES",
    "PlanRoom",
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
    "EVENT_PLANS",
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
    "weekday_mask",
]
