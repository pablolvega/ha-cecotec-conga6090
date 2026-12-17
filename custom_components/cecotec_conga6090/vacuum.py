"""Entidad aspirador."""
from __future__ import annotations

from typing import Any

from homeassistant.components.vacuum import (
    Segment,
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .conga6090 import CongaError
from .const import COMMAND_CLEAN_ROOMS, COMMAND_REFRESH_MAP
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity

ACTIVITY = {
    "docked": VacuumActivity.DOCKED,
    "idle": VacuumActivity.IDLE,
    "cleaning": VacuumActivity.CLEANING,
    "paused": VacuumActivity.PAUSED,
    "returning": VacuumActivity.RETURNING,
}


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaVacuum(entry.runtime_data)])


class CongaVacuum(CongaEntity, StateVacuumEntity):
    _attr_name = None  # la entidad principal toma el nombre del dispositivo
    _attr_supported_features = (
        VacuumEntityFeature.START
        | VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.STATE
        | VacuumEntityFeature.SEND_COMMAND
        | VacuumEntityFeature.CLEAN_AREA  # estancias asociables a áreas de HA
    )

    def __init__(self, coordinator: CongaCoordinator) -> None:
        super().__init__(coordinator, "vacuum")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.status is not None

    @property
    def activity(self) -> VacuumActivity | None:
        status = self.coordinator.data.status
        return ACTIVITY.get(status.state) if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        attrs: dict[str, Any] = {"rooms": {r.room_id: r.name for r in data.rooms}}
        if data.status:
            attrs["cleaning_room_id"] = data.status.cleaning_room_id
            attrs["fault_code"] = data.status.fault_code
        attrs["status_from_cloud_cache"] = data.status_from_server
        return attrs

    async def _run(self, coro: Any, action: str) -> None:
        try:
            await coro
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo {action}: {err}") from err

    @property
    def _client_robot(self) -> tuple[Any, int]:
        return self.coordinator.client, self.coordinator.robot_id

    async def async_start(self) -> None:
        client, robot = self._client_robot
        if self.activity == VacuumActivity.PAUSED:
            await self._run(client.resume(robot), "reanudar")
        else:
            await self._run(client.clean_all(robot), "empezar a limpiar")

    async def async_pause(self) -> None:
        client, robot = self._client_robot
        await self._run(client.pause(robot), "pausar")

    async def async_stop(self, **kwargs: Any) -> None:
        client, robot = self._client_robot
        await self._run(client.stop(robot), "parar")

    async def async_return_to_base(self, **kwargs: Any) -> None:
        client, robot = self._client_robot
        await self._run(client.return_to_base(robot), "volver a la base")

    async def async_get_segments(self) -> list[Segment]:
        """Estancias del robot, para asociarlas a las áreas de Home Assistant."""
        return [Segment(id=str(r.room_id), name=r.name) for r in self.coordinator.data.rooms]

    async def async_clean_segments(self, segment_ids: list[str], **kwargs: Any) -> None:
        client, robot = self._client_robot
        await self._run(client.clean_rooms(robot, [int(i) for i in segment_ids]), "limpiar las estancias")

    @callback
    def _handle_coordinator_update(self) -> None:
        # Si el robot rehace el mapa y cambian las estancias, HA avisa (Reparaciones)
        # para volver a asociarlas a las áreas.
        if self.registry_entry is not None:
            seen = self.last_seen_segments
            current = {str(r.room_id) for r in self.coordinator.data.rooms}
            if seen is not None and current and {s.id for s in seen} != current:
                self.async_create_segments_issue()
        super()._handle_coordinator_update()

    async def async_send_command(self, command: str, params: dict[str, Any] | list[Any] | None = None,
                                 **kwargs: Any) -> None:
        """``clean_rooms`` con ``{"rooms": [ids o nombres]}``, o ``refresh_map``."""
        client, robot = self._client_robot
        if command == COMMAND_REFRESH_MAP:
            await self.coordinator.async_refresh_map()
            return
        if command != COMMAND_CLEAN_ROOMS:
            raise ServiceValidationError(f"Comando desconocido: {command}")
        wanted = params.get("rooms") if isinstance(params, dict) else params
        if not wanted:
            raise ServiceValidationError('Indica las estancias: {"rooms": [12, "Cocina"]}')
        by_name = {r.name.casefold(): r.room_id for r in self.coordinator.data.rooms}
        ids: list[int] = []
        for item in wanted if isinstance(wanted, list) else [wanted]:
            if isinstance(item, int) or str(item).isdigit():
                ids.append(int(item))
            elif str(item).casefold() in by_name:
                ids.append(by_name[str(item).casefold()])
            else:
                raise ServiceValidationError(f"Estancia desconocida: {item}")
        await self._run(client.clean_rooms(robot, ids), "limpiar las estancias")
