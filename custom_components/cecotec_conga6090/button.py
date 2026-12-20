"""Botones: uno por estancia (limpiar solo esa estancia), actualizar el mapa y poner en hora."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import CongaError
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known: set[int] = set()

    @callback
    def add_new_rooms() -> None:
        new = [r for r in coordinator.data.rooms if r.room_id not in known]
        if not new:
            return
        known.update(r.room_id for r in new)
        async_add_entities(CongaRoomButton(coordinator, r.room_id) for r in new)

    async_add_entities([CongaRefreshMapButton(coordinator), CongaSyncTimeButton(coordinator)])
    add_new_rooms()
    # Si el robot crea estancias nuevas (mapa rehecho), aparecen sus botones sin reiniciar.
    entry.async_on_unload(coordinator.async_add_listener(add_new_rooms))
    entry.async_on_unload(coordinator.add_room_removal_listener(known.difference_update))


class CongaRoomButton(CongaEntity, ButtonEntity):
    _attr_translation_key = "clean_room"

    def __init__(self, coordinator: CongaCoordinator, room_id: int) -> None:
        super().__init__(coordinator, f"clean_room_{room_id}")
        self._room_id = room_id
        self._attr_translation_placeholders = {"room": self._room_name}

    @property
    def _room_name(self) -> str:
        room = next((r for r in self.coordinator.data.rooms if r.room_id == self._room_id), None)
        return room.name if room else str(self._room_id)

    @property
    def available(self) -> bool:
        # Disponible aunque se corte la nube un momento: el botón dará error si no hay conexión.
        return any(r.room_id == self._room_id for r in self.coordinator.data.rooms)

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        return {"room_id": self._room_id}

    async def async_press(self) -> None:
        try:
            await self.coordinator.client.clean_rooms(self.coordinator.robot_id, [self._room_id])
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo limpiar {self._room_name}: {err}") from err


class CongaRefreshMapButton(CongaEntity, ButtonEntity):
    _attr_translation_key = "refresh_map"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "refresh_map")

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_refresh_map()
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(str(err)) from err


class CongaSyncTimeButton(CongaEntity, ButtonEntity):
    """Pone en hora el robot (también se hace solo al cambiar la hora y una vez al día)."""

    _attr_translation_key = "sync_time"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "sync_time")

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_sync_time()
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo poner en hora el robot: {err}") from err
