"""Entidad aspirador."""
from __future__ import annotations

from typing import Any

from homeassistant.components.vacuum import (
    Segment,
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.core import HomeAssistant, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
import voluptuous as vol

from .conga6090 import CleaningPlan, CongaError
from .const import (
    COMMAND_CLEAN_ROOMS,
    COMMAND_CLEAR_ZONES,
    FAN_SPEEDS,
    HISTORY_DAYS,
    COMMAND_REFRESH_MAP,
    COMMAND_ROBOT,
    MAX_ZONES,
    MM_PER_M,
    SERVICE_CLEAN_ROOMS,
    SERVICE_CLEAN_ZONE,
    SERVICE_GET_HISTORY,
    SERVICE_DELETE_PLAN,
    SERVICE_MERGE_ROOMS,
    SERVICE_RENAME_ROOM,
    SERVICE_SAVE_PLAN,
    SERVICE_SPLIT_ROOM,
    WATER_LEVELS,
    WATER_OPTIONS,
    WEEKDAYS,
)
from .coordinator import CongaConfigEntry, CongaCoordinator
from .entity import CongaEntity

ACTIVITY = {
    "docked": VacuumActivity.DOCKED,
    "idle": VacuumActivity.IDLE,
    "cleaning": VacuumActivity.CLEANING,
    "paused": VacuumActivity.PAUSED,
    "returning": VacuumActivity.RETURNING,
    "error": VacuumActivity.ERROR,
}


ROOM_REF = vol.Any(cv.positive_int, cv.string)
PLAN_REF = vol.Any(cv.positive_int, cv.string)

SAVE_PLAN_SCHEMA = {
    vol.Optional("plan"): PLAN_REF,
    vol.Required("name"): vol.All(cv.string, vol.Length(min=1, max=30)),
    vol.Required("time"): cv.time,
    vol.Required("days"): vol.All(cv.ensure_list, [vol.In(WEEKDAYS)]),
    vol.Optional("rooms"): vol.All(cv.ensure_list, [ROOM_REF]),
    vol.Optional("enabled", default=True): cv.boolean,
    vol.Optional("repeat", default=True): cv.boolean,
    vol.Optional("wind_power"): vol.All(vol.Coerce(int), vol.Range(min=0, max=4)),
    vol.Optional("water_level"): vol.All(vol.Coerce(int), vol.In(WATER_LEVELS)),
    vol.Optional("twice_clean"): cv.boolean,
    vol.Optional("room_settings"): vol.All(cv.ensure_list, [vol.Schema({
        vol.Required("room"): ROOM_REF,
        vol.Optional("wind_power"): vol.All(vol.Coerce(int), vol.Range(min=0, max=4)),
        vol.Optional("water_level"): vol.All(vol.Coerce(int), vol.In(WATER_LEVELS)),
        vol.Optional("twice_clean"): cv.boolean,
        vol.Optional("clean_mode"): vol.In([0, 1]),
        vol.Optional("carpet_boost"): cv.boolean,
    })]),
}
CLEAN_ROOMS_SCHEMA = {
    vol.Required("rooms"): vol.All(cv.ensure_list, vol.Length(min=1), [ROOM_REF]),
    vol.Optional("wind_power"): vol.All(vol.Coerce(int), vol.Range(min=0, max=4)),
    vol.Optional("water_level"): vol.All(vol.Coerce(int), vol.In(WATER_LEVELS)),
    vol.Optional("twice_clean"): cv.boolean,
}


COORD = vol.Coerce(float)
POINT = vol.All(vol.ExactSequence([COORD, COORD]))
ZONE = vol.All(vol.ExactSequence([COORD, COORD, COORD, COORD]))


def _zone_list(value: Any) -> list[Any]:
    """Una zona ``[x1, y1, x2, y2]`` o una lista de zonas (lo que manda la tarjeta del mapa)."""
    value = cv.ensure_list(value)
    if len(value) == 4 and all(isinstance(v, (int, float, str)) for v in value):
        return [value]
    return value


CLEAN_ZONE_SCHEMA = {
    vol.Required("zones"): vol.All(_zone_list, vol.Length(min=1, max=MAX_ZONES), [ZONE]),
    vol.Optional("repeats", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=2)),
}
SPLIT_ROOM_SCHEMA = {
    vol.Required("line"): vol.All(cv.ensure_list, vol.Length(min=2), [POINT]),
    vol.Optional("room"): ROOM_REF,
}
MERGE_ROOMS_SCHEMA = {
    vol.Required("rooms"): vol.All(cv.ensure_list, vol.Length(min=2), [ROOM_REF]),
}


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([CongaVacuum(entry.runtime_data)])
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(SERVICE_SAVE_PLAN, SAVE_PLAN_SCHEMA, "async_save_plan")
    platform.async_register_entity_service(SERVICE_DELETE_PLAN, {vol.Required("plan"): PLAN_REF},
                                           "async_delete_plan")
    platform.async_register_entity_service(
        SERVICE_RENAME_ROOM,
        {vol.Required("room"): ROOM_REF, vol.Required("name"): vol.All(cv.string, vol.Length(min=1, max=30))},
        "async_rename_room")
    platform.async_register_entity_service(SERVICE_CLEAN_ZONE, CLEAN_ZONE_SCHEMA, "async_clean_zone")
    platform.async_register_entity_service(SERVICE_SPLIT_ROOM, SPLIT_ROOM_SCHEMA, "async_split_room")
    platform.async_register_entity_service(SERVICE_MERGE_ROOMS, MERGE_ROOMS_SCHEMA, "async_merge_rooms")
    platform.async_register_entity_service(SERVICE_CLEAN_ROOMS, CLEAN_ROOMS_SCHEMA, "async_clean_rooms")
    platform.async_register_entity_service(
        SERVICE_GET_HISTORY,
        {vol.Optional("days", default=HISTORY_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=365))},
        "async_get_history", supports_response=SupportsResponse.ONLY)


class CongaVacuum(CongaEntity, StateVacuumEntity):
    _attr_name = None  # la entidad principal toma el nombre del dispositivo
    _attr_translation_key = "conga"
    _attr_supported_features = (
        VacuumEntityFeature.START
        | VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.STATE
        | VacuumEntityFeature.SEND_COMMAND
        | VacuumEntityFeature.CLEAN_AREA  # estancias asociables a áreas de HA
        | VacuumEntityFeature.FAN_SPEED
    )
    _attr_fan_speed_list = list(FAN_SPEEDS)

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
            attrs["fault"] = data.status.fault.key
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

    @property
    def fan_speed(self) -> str | None:
        status = self.coordinator.data.status
        if status is None or status.wind_power is None or not 0 <= status.wind_power < len(FAN_SPEEDS):
            return None
        return FAN_SPEEDS[status.wind_power]

    async def async_set_fan_speed(self, fan_speed: str, **kwargs: Any) -> None:
        if fan_speed not in FAN_SPEEDS:
            raise ServiceValidationError(f"Potencia desconocida: {fan_speed}. Válidas: {', '.join(FAN_SPEEDS)}")
        c = self.coordinator
        await self._run(c.client.set_preference(c.robot_id, wind_power=FAN_SPEEDS.index(fan_speed)),
                        "cambiar la potencia")
        await c.async_request_refresh()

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
        if command == COMMAND_CLEAR_ZONES:
            await self._run(self.coordinator.async_edit_rooms(client.clear_zones(robot)), "borrar las zonas")
            return
        if command == COMMAND_ROBOT:
            # Para depurar: un comando tal cual al robot, p. ej. {"control": "set_mode", "type": 6, "value": 1}.
            data = dict(params) if isinstance(params, dict) else {}
            control = data.pop("control", None)
            if not control:
                raise ServiceValidationError('Indica el comando: {"control": "get_status", ...}')
            await self._run(client.robot_command(robot, str(control), data), f"mandar {control}")
            return
        if command != COMMAND_CLEAN_ROOMS:
            raise ServiceValidationError(f"Comando desconocido: {command}")
        wanted = params.get("rooms") if isinstance(params, dict) else params
        if not wanted:
            raise ServiceValidationError('Indica las estancias: {"rooms": [12, "Cocina"]}')
        ids = self._room_ids(wanted if isinstance(wanted, list) else [wanted])
        await self._run(client.clean_rooms(robot, ids), "limpiar las estancias")

    def _room_ids(self, refs: list[Any]) -> list[int]:
        """Ids de estancia a partir de ids o nombres (sin distinguir mayúsculas)."""
        by_name = {r.name.casefold(): r.room_id for r in self.coordinator.data.rooms}
        ids: list[int] = []
        for item in refs:
            if isinstance(item, int) or str(item).strip().isdigit():
                ids.append(int(item))
            elif str(item).strip().casefold() in by_name:
                ids.append(by_name[str(item).strip().casefold()])
            else:
                raise ServiceValidationError(f"Estancia desconocida: {item}")
        return ids

    def _plan(self, ref: Any) -> CleaningPlan:
        plans = self.coordinator.data.plans or []
        for p in plans:
            if str(p.plan_id) == str(ref).strip() or p.name.casefold() == str(ref).strip().casefold():
                return p
        names = ", ".join(f"{p.name} ({p.plan_id})" for p in plans) or "ninguna"
        raise ServiceValidationError(f"Programación desconocida: {ref}. Existentes: {names}")

    async def async_save_plan(self, name: str, time: Any, days: list[str], plan: Any = None,
                              rooms: list[Any] | None = None, enabled: bool = True, repeat: bool = True,
                              wind_power: int | None = None, water_level: int | None = None,
                              twice_clean: bool | None = None,
                              room_settings: list[dict[str, Any]] | None = None) -> None:
        """Crea una programación o, con ``plan``, reemplaza esa (mismo id)."""
        c = self.coordinator
        plan_id = self._plan(plan).plan_id if plan is not None else None
        room_ids = self._room_ids(rooms) if rooms else None
        per_room = {self._room_ids([s["room"]])[0]: {k: s[k] for k in ("wind_power", "water_level", "twice_clean", "clean_mode", "carpet_boost")
                                                 if k in s}
                    for s in room_settings or []}
        await self._run(c.async_plans_action(c.client.save_plan(
            c.robot_id, name=name, minute_of_day=time.hour * 60 + time.minute,
            days=[WEEKDAYS.index(d) for d in days], room_ids=room_ids, plan_id=plan_id,
            enabled=enabled, repeat=repeat, wind_power=wind_power, water_level=water_level,
            twice_clean=twice_clean, room_settings=per_room)), "guardar la programación")

    async def async_delete_plan(self, plan: Any) -> None:
        c = self.coordinator
        plan_id = self._plan(plan).plan_id
        await self._run(c.async_plans_action(c.client.delete_plan(c.robot_id, plan_id)),
                        "borrar la programación")

    async def async_rename_room(self, room: Any, name: str) -> None:
        room_id = self._room_ids([room])[0]
        await self._run(self.coordinator.async_rename_room(room_id, name), "cambiar el nombre de la estancia")

    async def async_clean_zone(self, zones: list[list[float]], repeats: int = 1) -> None:
        """Limpia rectángulos dibujados en el mapa: ``[x1, y1, x2, y2]`` en mm."""
        client, robot = self._client_robot
        meters = [[v / MM_PER_M for v in zone] for zone in zones]
        await self._run(client.clean_zones(robot, meters, twice_clean=repeats > 1), "limpiar la zona")

    async def async_split_room(self, line: list[list[float]], room: Any = None) -> None:
        """Divide una estancia con una línea (primer y último punto, en mm)."""
        c = self.coordinator
        room_id = self._room_ids([room])[0] if room is not None else None
        start, end = line[0], line[-1]
        await self._run(c.async_edit_rooms(c.client.split_room(
            c.robot_id, (start[0] / MM_PER_M, start[1] / MM_PER_M), (end[0] / MM_PER_M, end[1] / MM_PER_M),
            room_id)), "dividir la estancia")

    async def async_clean_rooms(self, rooms: list[Any], wind_power: int | None = None,
                                water_level: int | None = None, twice_clean: bool | None = None) -> None:
        """Limpia las estancias elegidas con la potencia, el agua y las pasadas indicadas."""
        client, robot = self._client_robot
        await self._run(client.clean_rooms(robot, self._room_ids(rooms), wind_power=wind_power,
                                           water_level=water_level, twice_clean=twice_clean),
                        "limpiar las estancias")

    async def async_get_history(self, days: int = HISTORY_DAYS) -> ServiceResponse:
        """Limpiezas de los últimos ``days`` días (las más recientes primero)."""
        client, robot = self._client_robot
        try:
            records = await client.get_history(robot, days)
        except CongaError as err:
            raise HomeAssistantError(f"No se pudo leer el historial: {err}") from err
        return {"records": [history_record(r) for r in records]}

    async def async_merge_rooms(self, rooms: list[Any]) -> None:
        c = self.coordinator
        await self._run(c.async_edit_rooms(c.client.merge_rooms(c.robot_id, self._room_ids(rooms))),
                        "unir las estancias")


def history_record(r: Any) -> dict[str, Any]:
    """Una limpieza del historial tal como la devuelve ``get_history`` (y la usa la tarjeta)."""
    water = {v: k for k, v in WATER_OPTIONS.items()}
    return {
        "id": r.record_id, "begin": r.begin.isoformat(), "end": r.end.isoformat(),
        "duration_min": r.duration_min, "area_m2": r.area_m2, "status": r.status,
        "fan_speed": FAN_SPEEDS[r.wind_power] if r.wind_power is not None and 0 <= r.wind_power < len(FAN_SPEEDS) else None,
        "water": water.get(r.water_level) if r.water_level is not None else None,
        "clean_type": r.clean_type, "map_name": r.map_name, "room_name": r.room_name,
        "image": r.image_path or None,
    }
