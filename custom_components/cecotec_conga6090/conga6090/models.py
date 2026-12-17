"""Modelos de datos de alto nivel."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .const import (
    WORK_MODE_CLEANING,
    WORK_MODE_IDLE,
    WORK_MODE_PAUSED,
    WORK_MODE_RESUMING,
    WORK_MODE_RETURNING,
)

STATE_DOCKED = "docked"
STATE_IDLE = "idle"
STATE_CLEANING = "cleaning"
STATE_PAUSED = "paused"
STATE_RETURNING = "returning"
STATE_UNKNOWN = "unknown"


def _json(v: Any) -> Any:
    """El servidor manda algunos campos como texto con JSON dentro (``'[{...}]'``)."""
    if isinstance(v, str) and v[:1] in ("{", "["):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Device:
    robot_id: int
    name: str
    model: str
    firmware: str
    online: bool
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_bind(cls, d: dict[str, Any]) -> Device:
        versions = _json(d.get("versions"))
        first = versions[0] if isinstance(versions, list) and versions else {}
        return cls(
            robot_id=_int(d.get("robotId")),
            name=d.get("nickname") or "Conga 6090",
            model=d.get("modeType") or "CRL30S",
            firmware=first.get("versionName", "") if isinstance(first, dict) else "",
            online=_int(d.get("status")) == 1,
            raw=d,
        )

    @property
    def last_status(self) -> RobotStatus | None:
        """Último estado que guarda el servidor (puede ser antiguo)."""
        stats = _json(self.raw.get("stats"))
        data = _json(stats.get("data")) if isinstance(stats, dict) else None
        if isinstance(data, dict) and "workMode" in data:
            return RobotStatus.from_push(data, robot_id=self.robot_id)
        return None


@dataclass(frozen=True)
class RobotStatus:
    robot_id: int
    work_mode: int
    charging: bool
    battery: int
    fault_code: int
    clean_time_min: int
    clean_area_m2: float
    cleaning_room_id: int | None
    map_id: int | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_push(cls, d: dict[str, Any], robot_id: int | None = None) -> RobotStatus:
        room = _int(d.get("cleaning_roomId"))
        map_id = _int(d.get("map_head_id"))
        return cls(
            robot_id=_int(d.get("did"), robot_id or 0),
            work_mode=_int(d.get("workMode")),
            charging=_int(d.get("chargeStatus")) == 1,
            # La app recorta a 0–100; en la base y llena el robot envía 200.
            battery=max(0, min(100, _int(d.get("battary")))),
            fault_code=_int(d.get("faultCode")),
            clean_time_min=_int(d.get("cleanTime")),
            # Por confirmar: cleanSize parece venir en centésimas de m².
            clean_area_m2=_int(d.get("cleanSize")) / 100,
            cleaning_room_id=room or None,
            map_id=map_id or None,
            raw=d,
        )

    @property
    def state(self) -> str:
        if self.work_mode in (WORK_MODE_CLEANING, WORK_MODE_RESUMING):
            return STATE_CLEANING
        if self.work_mode == WORK_MODE_PAUSED:
            return STATE_PAUSED
        if self.work_mode == WORK_MODE_RETURNING:
            return STATE_RETURNING
        if self.work_mode == WORK_MODE_IDLE:
            return STATE_DOCKED if self.charging else STATE_IDLE
        return STATE_UNKNOWN


@dataclass(frozen=True)
class CleaningRecord:
    begin: datetime
    end: datetime
    duration_min: int
    area_m2: float
    status: int
    image_path: str
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> CleaningRecord:
        return cls(
            begin=datetime.fromtimestamp(_int(d.get("beginTime")), tz=timezone.utc),
            end=datetime.fromtimestamp(_int(d.get("endTime")), tz=timezone.utc),
            duration_min=_int(d.get("cleanTime")),
            area_m2=_int(d.get("totalArea")) / 100,
            status=_int(d.get("taskStatus")),
            image_path=d.get("sweepImgUrl") or "",
            raw=d,
        )
