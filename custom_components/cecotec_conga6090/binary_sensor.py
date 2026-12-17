"""Aviso de fallo: el robot informa de un código que no es de funcionamiento normal."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import NORMAL_FAULT_CODES
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaProblem(entry.runtime_data)])


class CongaProblem(CongaEntity, BinarySensorEntity):
    """Encendido si ``faultCode`` no es uno de los códigos normales (API.md §4.3)."""

    _attr_translation_key = "problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "problem")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.status is not None

    @property
    def is_on(self) -> bool | None:
        status = self.coordinator.data.status
        return None if status is None else status.fault_code not in NORMAL_FAULT_CODES

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.coordinator.data.status
        return {"codigo": status.fault_code if status else None}
