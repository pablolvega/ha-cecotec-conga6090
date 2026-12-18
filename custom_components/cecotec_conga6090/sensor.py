"""Sensores: batería, estado y datos de la limpieza."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfArea, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import PROBLEM_KEYS, STATUS_KEYS, RobotStatus
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity
from .plans import describe, next_run

STATES = ["docked", "idle", "cleaning", "paused", "returning", "error", "unknown"]
NO_FAULT = "none"


def _error(s: RobotStatus) -> str:
    """Clave del problema (cepillo atascado, depósito lleno...) o ``none``."""
    fault = s.fault
    return fault.key if fault.is_problem and fault.key else NO_FAULT


def _message(s: RobotStatus) -> str:
    """Clave del mensaje de estado (cargando, volviendo a la base...) o ``none``."""
    fault = s.fault
    return fault.key if fault.kind == "status" and fault.key else NO_FAULT


@dataclass(frozen=True, kw_only=True)
class CongaSensorDescription(SensorEntityDescription):
    value: Callable[[RobotStatus], int | float | str | None]


SENSORS: tuple[CongaSensorDescription, ...] = (
    CongaSensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s: s.battery,
    ),
    CongaSensorDescription(
        key="state",
        translation_key="state",
        device_class=SensorDeviceClass.ENUM,
        options=STATES,
        value=lambda s: s.state,
    ),
    CongaSensorDescription(
        key="error",
        translation_key="error",
        device_class=SensorDeviceClass.ENUM,
        options=[NO_FAULT, *PROBLEM_KEYS],
        value=_error,
    ),
    CongaSensorDescription(
        key="message",
        translation_key="message",
        device_class=SensorDeviceClass.ENUM,
        options=[NO_FAULT, *STATUS_KEYS],
        value=_message,
    ),
    CongaSensorDescription(
        key="clean_time",
        translation_key="clean_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda s: s.clean_time_min,
    ),
    CongaSensorDescription(
        key="clean_area",
        translation_key="clean_area",
        device_class=SensorDeviceClass.AREA,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        suggested_display_precision=1,
        value=lambda s: s.clean_area_m2,
    ),
    CongaSensorDescription(
        key="fault_code",
        translation_key="fault_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: s.fault_code,
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities([*(CongaSensor(coordinator, d) for d in SENSORS),
                        CongaPlansSensor(coordinator), CongaNextPlanSensor(coordinator)])


class CongaSensor(CongaEntity, SensorEntity):
    entity_description: CongaSensorDescription

    def __init__(self, coordinator, description: CongaSensorDescription) -> None:  # noqa: ANN001
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.status is not None

    @property
    def native_value(self) -> int | float | str | None:
        status = self.coordinator.data.status
        return self.entity_description.value(status) if status else None


class CongaPlansSensor(CongaEntity, SensorEntity):
    """Número de programaciones activas; la lista completa va en los atributos."""

    _attr_translation_key = "plans"
    _attr_native_unit_of_measurement = None

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "plans")

    @property
    def available(self) -> bool:
        return self.coordinator.data.plans is not None

    @property
    def native_value(self) -> int | None:
        plans = self.coordinator.data.plans
        return None if plans is None else sum(p.enabled for p in plans)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"planes": [describe(p) for p in self.coordinator.data.plans or []]}


class CongaNextPlanSensor(CongaEntity, SensorEntity):
    """Cuándo empieza la próxima limpieza programada."""

    _attr_translation_key = "next_plan"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "next_plan")

    @property
    def available(self) -> bool:
        return self.coordinator.data.plans is not None

    def _next(self):  # noqa: ANN202
        return next_run(self.coordinator.data.plans, dt_util.now(), dt_util.get_default_time_zone())

    @property
    def native_value(self) -> datetime | None:
        found = self._next()
        return found[0] if found else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        found = self._next()
        return describe(found[1]) if found else {}
