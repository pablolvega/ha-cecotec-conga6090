"""Entidad base: dispositivo común y disponibilidad."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import CongaCoordinator


class CongaEntity(CoordinatorEntity[CongaCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: CongaCoordinator, key: str) -> None:
        super().__init__(coordinator)
        robot_id = coordinator.robot_id
        self._attr_unique_id = f"{robot_id}_{key}"
        device = coordinator.data.device if coordinator.data else None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(robot_id))},
            manufacturer=MANUFACTURER,
            model="Conga 6090",
            model_id=device.model if device else "CRL30S",
            name=coordinator.config_entry.title,
            sw_version=device.firmware if device else None,
        )
