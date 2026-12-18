"""Códigos ``faultCode`` del robot (API.md §4.4).

Los códigos y sus grupos salen de las constantes de la app (``ErrorDevice``) y de cómo los
muestra (``HomeFragmentNew.handleWarn``); las claves y descripciones son nuestras. El estado
trae también el grupo en el campo ``type``:

- 0 ``error``: fallo interno (100–200); la app pide contactar con el servicio técnico.
- 1 ``fault``: incidencia que para la limpieza (5xx): cepillo atascado, sin depósito...
- 2 ``warning``: aviso (20xx): depósito lleno, batería baja para la programación...
- 3 ``status``: mensaje informativo (21xx): cargando, volviendo a la base...
"""
from __future__ import annotations

from dataclasses import dataclass

KIND_ERROR = "error"
KIND_FAULT = "fault"
KIND_WARNING = "warning"
KIND_STATUS = "status"
KIND_NONE = "none"

# Valor del campo ``type`` del estado para cada grupo.
KIND_BY_TYPE = {0: KIND_ERROR, 1: KIND_FAULT, 2: KIND_WARNING, 3: KIND_STATUS}

INTERNAL_ERROR = "internal_error"
UNKNOWN_FAULT = "unknown_fault"

# código: (grupo, clave)
FAULTS: dict[int, tuple[str, str]] = {
    500: (KIND_FAULT, "lidar_blocked"),
    501: (KIND_FAULT, "wheels_lifted"),
    502: (KIND_FAULT, "battery_too_low_to_start"),
    503: (KIND_FAULT, "dust_bin_missing"),
    504: (KIND_FAULT, "magnetic_interference"),
    505: (KIND_FAULT, "undock_failed"),
    506: (KIND_FAULT, "wall_sensor_blocked"),
    507: (KIND_FAULT, "relocalization_failed"),
    508: (KIND_FAULT, "robot_tilted"),
    509: (KIND_FAULT, "cliff_sensor_blocked"),
    510: (KIND_FAULT, "bumper_stuck"),
    511: (KIND_FAULT, "dock_not_reached"),
    512: (KIND_FAULT, "place_on_dock"),
    513: (KIND_FAULT, "robot_trapped"),
    514: (KIND_FAULT, "robot_trapped"),
    515: (KIND_FAULT, "dock_problem"),
    516: (KIND_FAULT, "battery_temperature"),
    517: (KIND_FAULT, "updating"),
    518: (KIND_FAULT, "charge_required"),
    519: (KIND_FAULT, "main_brush_stuck"),
    520: (KIND_FAULT, "side_brush_stuck"),
    521: (KIND_FAULT, "water_tank_missing"),
    522: (KIND_FAULT, "mop_missing"),
    523: (KIND_FAULT, "filter_check"),
    524: (KIND_FAULT, "power_switch_off"),
    525: (KIND_FAULT, "water_tank_empty"),
    526: (KIND_FAULT, "mop_dirty"),
    527: (KIND_FAULT, "dust_bin_full"),
    530: (KIND_FAULT, "battery_temperature"),
    531: (KIND_STATUS, "battery_temperature_ok"),
    2000: (KIND_WARNING, "dust_bin_full"),
    2001: (KIND_WARNING, "left_brush_stuck"),
    2002: (KIND_WARNING, "right_brush_stuck"),
    2003: (KIND_WARNING, "battery_too_low_for_schedule"),
    2100: (KIND_STATUS, "returning_unfinished"),
    2101: (KIND_STATUS, "charging_unfinished"),
    2102: (KIND_STATUS, "returning_finished"),
    2103: (KIND_STATUS, "charging"),
    2104: (KIND_STATUS, "returning"),
    2105: (KIND_STATUS, "charged"),
    2106: (KIND_STATUS, "charging_to_resume"),
    2107: (KIND_STATUS, "scheduled_cleaning"),
    2108: (KIND_STATUS, "relocalizing"),
    2109: (KIND_STATUS, "repeat_cleaning"),
    2110: (KIND_STATUS, "self_check"),
}

PROBLEM_KINDS = frozenset({KIND_ERROR, KIND_FAULT, KIND_WARNING})

# Claves de los problemas (para un sensor de tipo enumeración), sin repetir y en orden.
PROBLEM_KEYS: tuple[str, ...] = tuple(dict.fromkeys(
    [INTERNAL_ERROR, *(key for kind, key in FAULTS.values() if kind in PROBLEM_KINDS), UNKNOWN_FAULT]))
STATUS_KEYS: tuple[str, ...] = tuple(dict.fromkeys(key for kind, key in FAULTS.values() if kind == KIND_STATUS))


@dataclass(frozen=True)
class Fault:
    code: int
    kind: str  # error, fault, warning, status o none
    key: str | None  # None si no hay código

    @property
    def is_problem(self) -> bool:
        return self.kind in PROBLEM_KINDS


def _kind_by_range(code: int) -> str | None:
    if 100 <= code <= 200:
        return KIND_ERROR
    if 500 <= code < 600:
        return KIND_FAULT
    if 2000 <= code < 2100:
        return KIND_WARNING
    if 2100 <= code < 2200:
        return KIND_STATUS
    return None


def describe_fault(code: int, fault_type: int | None = None) -> Fault:
    """Grupo y clave de un ``faultCode``. ``fault_type`` es el campo ``type`` del estado."""
    if not code:
        return Fault(0, KIND_NONE, None)
    if code in FAULTS:
        kind, key = FAULTS[code]
        return Fault(code, kind, key)
    # El rango del código manda: el campo ``type`` a veces llega con el valor de antes.
    kind = _kind_by_range(code) or KIND_BY_TYPE.get(fault_type) or KIND_FAULT  # desconocido: avisar
    if kind == KIND_ERROR:
        return Fault(code, kind, INTERNAL_ERROR)
    return Fault(code, kind, UNKNOWN_FAULT if kind in PROBLEM_KINDS else None)
