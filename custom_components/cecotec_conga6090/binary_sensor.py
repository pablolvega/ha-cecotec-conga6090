"""Aviso de fallo del robot y estado de la sesión en la nube."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import NORMAL_FAULT_CODES
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaProblem(entry.runtime_data), CongaCloud(entry.runtime_data)])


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


class CongaCloud(CongaEntity, BinarySensorEntity):
    """Conectado a la nube. Apagado con ``otra_sesion`` = la app (misma cuenta) nos ha echado."""

    _attr_translation_key = "cloud"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "cloud")

    @property
    def available(self) -> bool:
        return True  # justo cuando no hay conexión es cuando más interesa

    @property
    def is_on(self) -> bool:
        return self.coordinator.client.connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        client = self.coordinator.client
        return {
            "otra_sesion": client.kicked,
            "reintento_en_s": round(client.retry_in),
            "expulsiones_seguidas": client.kick_streak,
        }
