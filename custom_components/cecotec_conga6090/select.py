"""Nivel de agua por defecto del robot (``set_preference`` tipo 2)."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import CongaError
from .const import WATER_OPTIONS
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaWaterLevel(entry.runtime_data)])


class CongaWaterLevel(CongaEntity, SelectEntity):
    _attr_translation_key = "water_level"
    _attr_options = list(WATER_OPTIONS)

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "water_level")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.status is not None

    @property
    def current_option(self) -> str | None:
        status = self.coordinator.data.status
        value = status.water_level if status else None
        return next((k for k, v in WATER_OPTIONS.items() if v == value), None)

    async def async_select_option(self, option: str) -> None:
        c = self.coordinator
        try:
            await c.client.set_preference(c.robot_id, water_level=WATER_OPTIONS[option])
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo cambiar el nivel de agua: {err}") from err
        await c.async_request_refresh()
