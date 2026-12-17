"""Imagen con el mapa: siempre el último mapa válido (también tras reiniciar HA)."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import RobotMap
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaMapImage(hass, entry.runtime_data)])


class CongaMapImage(CongaEntity, ImageEntity):
    _attr_translation_key = "map"
    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, coordinator: CongaCoordinator) -> None:
        CongaEntity.__init__(self, coordinator, "map")
        ImageEntity.__init__(self, hass)
        self._rendered_for: RobotMap | None = None
        self._png: bytes | None = None
        self._attr_image_last_updated = coordinator.data.map_updated

    @property
    def available(self) -> bool:
        # El mapa guardado se sigue mostrando aunque la nube no responda.
        return self.coordinator.data.map is not None

    @property
    def image_last_updated(self) -> datetime | None:
        return self.coordinator.data.map_updated

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.data.map is not self._rendered_for:
            self._png = None
            self._cached_image = None
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        robot_map = self.coordinator.data.map
        if robot_map is None:
            return None
        if self._png is None or robot_map is not self._rendered_for:
            self._png = await self.hass.async_add_executor_job(robot_map.render_png)
            self._rendered_for = robot_map
        return self._png
