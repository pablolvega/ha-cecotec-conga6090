"""Sensores: batería, estado y datos de la limpieza."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfArea, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import RobotStatus
from .coordinator import CongaConfigEntry
from .entity import CongaEntity

STATES = ["docked", "idle", "cleaning", "paused", "returning", "unknown"]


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
    async_add_entities(CongaSensor(coordinator, d) for d in SENSORS)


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
