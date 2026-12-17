"""Un campo de texto por estancia: cambiar su nombre en el robot."""
from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import CongaError
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity

MAX_ROOM_NAME = 30


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known: set[int] = set()

    @callback
    def add_new_rooms() -> None:
        new = [r for r in coordinator.data.rooms if r.room_id not in known]
        if new:
            known.update(r.room_id for r in new)
            async_add_entities(CongaRoomName(coordinator, r.room_id) for r in new)

    add_new_rooms()
    entry.async_on_unload(coordinator.async_add_listener(add_new_rooms))
    entry.async_on_unload(coordinator.add_room_removal_listener(known.difference_update))


class CongaRoomName(CongaEntity, TextEntity):
    _attr_translation_key = "room_name"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min = 1
    _attr_native_max = MAX_ROOM_NAME

    def __init__(self, coordinator: CongaCoordinator, room_id: int) -> None:
        super().__init__(coordinator, f"room_name_{room_id}")
        self._room_id = room_id
        # El nombre de la entidad se fija al crearla (tras renombrar, se actualiza al reiniciar).
        self._attr_translation_placeholders = {"room": self.native_value or str(room_id)}

    @property
    def available(self) -> bool:
        return any(r.room_id == self._room_id for r in self.coordinator.data.rooms)

    @property
    def native_value(self) -> str | None:
        room = next((r for r in self.coordinator.data.rooms if r.room_id == self._room_id), None)
        return room.name if room else None

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        return {"room_id": self._room_id}

    async def async_set_value(self, value: str) -> None:
        if value.strip() == (self.native_value or ""):
            return
        try:
            await self.coordinator.async_rename_room(self._room_id, value)
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo cambiar el nombre de la estancia: {err}") from err
