"""Modelos de datos de alto nivel."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from collections.abc import Iterable
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .faults import FAULTS, KIND_STATUS, Fault, describe_fault
from .const import (
    WORK_MODES_CLEANING,
    WORK_MODES_ERROR,
    WORK_MODES_IDLE,
    WORK_MODES_PAUSED,
    WORK_MODES_RETURNING,
)

STATE_DOCKED = "docked"
STATE_IDLE = "idle"
STATE_CLEANING = "cleaning"
STATE_PAUSED = "paused"
STATE_RETURNING = "returning"
STATE_ERROR = "error"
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
    wind_power: int | None = None  # cleanPerference: potencia por defecto (set_preference tipo 1)
    water_level: int | None = None  # waterlevel: agua por defecto (set_preference tipo 2)
    fault_type: int | None = None  # type: grupo del faultCode (0 error, 1 incidencia, 2 aviso, 3 estado)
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
            wind_power=_int(d["cleanPerference"]) if "cleanPerference" in d else None,
            water_level=_int(d["waterlevel"]) if "waterlevel" in d else None,
            fault_type=_int(d["type"]) if "type" in d else None,
            raw=d,
        )

    @property
    def fault(self) -> Fault:
        """Qué significa ``faultCode`` (grupo y clave, ver ``faults.py``)."""
        return describe_fault(self.fault_code, self.fault_type)

    @property
    def state(self) -> str:
        if self.work_mode in WORK_MODES_CLEANING:
            return STATE_CLEANING
        if self.work_mode in WORK_MODES_PAUSED:
            return STATE_PAUSED
        if self.work_mode in WORK_MODES_RETURNING:
            return STATE_RETURNING
        if self.work_mode in WORK_MODES_ERROR:
            return STATE_ERROR
        if self.work_mode in WORK_MODES_IDLE:
            return STATE_DOCKED if self.charging else STATE_IDLE
        return STATE_UNKNOWN


def history_image_name(value: str) -> str:
    """Nombre de la imagen de una limpieza, venga como ruta o como dirección de descarga.

    ``sweepImgUrl`` llega como ``/sweeper-report/robot/nas/downLoad?name=oss-sweeper-report/…png``;
    lo que hace falta para bajarla es el parámetro ``name``.
    """
    value = (value or "").strip()
    if "?" in value:
        names = parse_qs(urlsplit(value).query).get("name")
        return names[0] if names else ""
    return value


@dataclass(frozen=True)
class CleaningRecord:
    begin: datetime
    end: datetime
    duration_min: int
    area_m2: float
    status: int               # taskStatus: 1 completada, 2 interrumpida (por confirmar)
    image_path: str           # sweepImgUrl (solo el parámetro name): PNG del mapa de esa limpieza
    record_id: str = ""
    wind_power: int | None = None   # cleanPerfer: 0 apagada, 1 eco, 2 normal, 3 turbo, 4 auto
    water_level: int | None = None  # waterCtrl: 10 sin agua … 13 alta
    clean_type: int | None = None   # cleanType (52 en una limpieza completa; sin descifrar)
    mopping: int | None = None      # sweepOrMopping
    map_name: str = ""
    room_name: str = ""
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> CleaningRecord:
        return cls(
            begin=datetime.fromtimestamp(_int(d.get("beginTime")), tz=timezone.utc),
            end=datetime.fromtimestamp(_int(d.get("endTime")), tz=timezone.utc),
            duration_min=_int(d.get("cleanTime")),
            area_m2=_int(d.get("totalArea")) / 100,
            status=_int(d.get("taskStatus")),
            image_path=history_image_name(str(d.get("sweepImgUrl") or "")),
            record_id=str(d.get("id") or d.get("taskId") or ""),
            wind_power=_int(d["cleanPerfer"]) if d.get("cleanPerfer") is not None else None,
            water_level=_int(d["waterCtrl"]) if d.get("waterCtrl") is not None else None,
            clean_type=_int(d["cleanType"]) if d.get("cleanType") is not None else None,
            mopping=_int(d["sweepOrMopping"]) if d.get("sweepOrMopping") is not None else None,
            map_name=str(d.get("mapName") or ""),
            room_name=str(d.get("roomName") or ""),
            raw=d,
        )


# Bits de ``weekday`` en las programaciones: bit 0 = domingo, bit 1 = lunes … bit 6 = sábado
# (la app usa ``1 << (Calendar.DAY_OF_WEEK - 1)``; confirmado con un plan de martes y jueves = 20).
WEEKDAY_BIT_OF_MONDAY = 1


def weekday_mask(days: Iterable[int]) -> int:
    """Máscara ``weekday`` a partir de días 0 = lunes … 6 = domingo (``datetime.weekday()``)."""
    mask = 0
    for d in days:
        d = int(d)
        if not 0 <= d <= 6:
            raise ValueError(f"día de la semana fuera de rango: {d}")
        mask |= 1 << ((d + WEEKDAY_BIT_OF_MONDAY) % 7)
    return mask

# faultCode que no son fallos: los mensajes de estado (21xx) y 0. Se mantiene por compatibilidad;
# mejor ``RobotStatus.fault.is_problem``.
NORMAL_FAULT_CODES = frozenset({0, *(code for code, (kind, _) in FAULTS.items() if kind == KIND_STATUS)})


@dataclass(frozen=True)
class PlanRoom:
    room_id: int
    name: str
    wind_power: int
    water_level: int
    twice_clean: bool
    clean_mode: int = 0       # 0 auto, 1 solo bordes (``cleanmode``)
    carpet_boost: bool = False  # turbo en alfombras (``carpet``)


@dataclass(frozen=True)
class CleaningPlan:
    """Programación guardada en el robot (``getOrder6090``, API.md §7.2)."""

    plan_id: int
    name: str
    enabled: bool
    repeat: bool
    weekday_mask: int
    minute_of_day: int
    rooms: tuple[PlanRoom, ...]
    raw: dict[str, Any] = field(repr=False, default_factory=dict, compare=False)

    @classmethod
    def from_order(cls, d: dict[str, Any]) -> CleaningPlan:
        rooms = tuple(
            PlanRoom(_int(r.get("room_id")), str(r.get("room_name") or f"Estancia {r.get('room_id')}"),
                     _int(r.get("windpower")), _int(r.get("waterlevel")), bool(_int(r.get("twiceclean"))),
                     _int(r.get("cleanmode")), bool(_int(r.get("carpet"))))
            for r in d.get("roomPer") or [] if isinstance(r, dict))
        return cls(plan_id=_int(d.get("orderid")), name=str(d.get("order_name") or "Plan"),
                   enabled=bool(_int(d.get("enable"))), repeat=bool(_int(d.get("repeat"))),
                   weekday_mask=_int(d.get("weekday")), minute_of_day=_int(d.get("day_time")),
                   rooms=rooms, raw=d)

    @property
    def time(self) -> str:
        return f"{self.minute_of_day // 60:02d}:{self.minute_of_day % 60:02d}"

    @property
    def weekdays(self) -> list[int]:
        """Días de la semana (0 = lunes … 6 = domingo), como ``datetime.weekday()``."""
        return [d for d in range(7) if self.weekday_mask >> ((d + WEEKDAY_BIT_OF_MONDAY) % 7) & 1]
