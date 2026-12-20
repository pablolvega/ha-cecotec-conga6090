"""Coordinador: estado por consulta (30–60 s) y por push, con caché persistente del mapa."""
from __future__ import annotations

import base64
import logging
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .conga6090 import (
    EVENT_AUTH,
    EVENT_CONNECTED,
    EVENT_DISCONNECTED,
    EVENT_KICKED,
    EVENT_MAP,
    EVENT_PLANS,
    EVENT_STATUS,
    CongaAuthError,
    CongaClient,
    CleaningPlan,
    CongaError,
    Device,
    RobotMap,
    RobotStatus,
    Room,
)
from .const import (
    PLANS_REFRESH,
    CONF_ROBOT_ID,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAP_POLL_WHILE_ACTIVE,
    MAP_REFRESH_IDLE,
    MAP_STALE_WHILE_CLEANING,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    STORAGE_SAVE_DELAY,
    STORAGE_VERSION,
    TIME_SYNC_REFRESH,
)

_LOGGER = logging.getLogger(__name__)

ACTIVE_STATES = {"cleaning", "paused", "returning"}
# Entidades que se crean por estancia (unique_id = "<robot>_<clave>_<estancia>")
ROOM_ENTITY_KEYS = ("clean_room", "room_name")

type CongaConfigEntry = ConfigEntry[CongaCoordinator]


@dataclass(frozen=True)
class CongaData:
    """Lo que ven las entidades."""

    status: RobotStatus | None = None
    map: RobotMap | None = None
    map_updated: datetime | None = None
    rooms: list[Room] = field(default_factory=list)
    device: Device | None = None
    status_from_server: bool = False  # True si el robot no contestó y es el estado guardado en la nube
    plans: list[CleaningPlan] | None = None  # None = todavía no se han leído
    plans_updated: datetime | None = None


class CongaCoordinator(DataUpdateCoordinator[CongaData]):
    """Mantiene la conexión con la nube y el último mapa y estancias válidos."""

    config_entry: CongaConfigEntry

    def __init__(self, hass: HomeAssistant, entry: CongaConfigEntry, client: CongaClient) -> None:
        interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        interval = max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, interval))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.data[CONF_ROBOT_ID]}",
            update_interval=timedelta(seconds=interval),
            always_update=False,
        )
        self.client = client
        self.robot_id = int(entry.data[CONF_ROBOT_ID])
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}", private=True)
        self._last_state: str | None = None
        self._map_due = True
        self._map_polling = False
        self._closed = False
        self._map_blob: str | None = None  # mapa comprimido para la caché
        self._time_offset: int | None = None  # diferencia con UTC enviada al robot la última vez
        self._time_synced: datetime | None = None
        self._unsub_client = client.add_listener(self._on_client_event)
        self._room_removal_listeners: list[Callable[[set[int]], None]] = []
        self.data = CongaData()

    # ------------------------------------------------------------------ caché persistente

    async def async_load_cache(self) -> None:
        """Recupera el último mapa y estancias válidos guardados (sobrevive a reinicios)."""
        stored = await self._store.async_load()
        if not stored or stored.get("robot_id") != self.robot_id:
            return
        rooms = [Room(int(r[0]), str(r[1]), r[2] if len(r) > 2 else None, r[3] if len(r) > 3 else None)
                 for r in stored.get("rooms") or []]
        robot_map = None
        if stored.get("map"):
            try:
                robot_map = await self.hass.async_add_executor_job(
                    _decode_cached_map, stored["map"], stored.get("map_id"))
                if not robot_map.is_valid():
                    robot_map = None
            except Exception:  # noqa: BLE001
                _LOGGER.warning("El mapa guardado está dañado; se descarta")
        if robot_map is not None:
            self._map_blob = stored["map"]
        updated = dt_util.parse_datetime(stored.get("map_updated") or "")
        self.data = replace(self.data, map=robot_map, rooms=rooms or (robot_map.rooms if robot_map else []),
                            map_updated=updated if robot_map else None)
        _LOGGER.debug("Caché cargada: %d estancias, mapa %s", len(self.data.rooms), bool(robot_map))

    @callback
    def _cache_payload(self) -> dict[str, Any]:
        # Lo llama Store al guardar (en el bucle): el mapa comprimido se prepara al recibirlo.
        d = self.data
        out: dict[str, Any] = {
            "robot_id": self.robot_id,
            "rooms": [[r.room_id, r.name, r.label_x, r.label_y] for r in d.rooms],
        }
        if d.map is not None and self._map_blob is not None:
            out["map"] = self._map_blob
            out["map_id"] = d.map.map_id
            out["map_updated"] = d.map_updated.isoformat() if d.map_updated else None
        return out

    @callback
    def _schedule_save(self) -> None:
        self._store.async_delay_save(self._cache_payload, STORAGE_SAVE_DELAY)

    # ------------------------------------------------------------------ datos

    @callback
    def _with_map(self, data: CongaData, robot_map: RobotMap) -> CongaData:
        """Aplica un mapa nuevo solo si es válido; las estancias solo si no están vacías."""
        if not robot_map.is_valid():
            return data
        rooms = robot_map.rooms or data.rooms
        self._map_due = False
        new = replace(data, map=robot_map, map_updated=dt_util.utcnow(), rooms=rooms)
        self.config_entry.async_create_background_task(
            self.hass, self._async_cache_map(robot_map), f"{DOMAIN} guardar mapa")
        return new

    async def _async_cache_map(self, robot_map: RobotMap) -> None:
        self._map_blob = await self.hass.async_add_executor_job(_encode_map, robot_map)
        self._schedule_save()

    @callback
    def _on_client_event(self, event: str, robot_id: int | None, payload: Any) -> None:
        if event == EVENT_AUTH:
            self._persist_token(payload)
            return
        if event in (EVENT_CONNECTED, EVENT_DISCONNECTED, EVENT_KICKED):
            self.async_update_listeners()  # sensor de sesión en la nube
            return
        if robot_id != self.robot_id or self.data is None:
            return
        if event == EVENT_STATUS:
            self._track_transition(payload)
            self.async_set_updated_data(replace(self.data, status=payload, status_from_server=False))
            self._maybe_poll_map(payload)
        elif event == EVENT_MAP:
            self.async_set_updated_data(self._with_map(self.data, payload))
        elif event == EVENT_PLANS:
            self.async_set_updated_data(replace(self.data, plans=list(payload), plans_updated=dt_util.utcnow()))

    @callback
    def _persist_token(self, payload: dict[str, Any]) -> None:
        entry = self.config_entry
        token, user_id = payload.get("token"), payload.get("user_id")
        if token and (entry.data.get(CONF_TOKEN) != token or entry.data.get(CONF_USER_ID) != user_id):
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_TOKEN: token, CONF_USER_ID: user_id})

    @callback
    def _track_transition(self, status: RobotStatus) -> None:
        """Al terminar una limpieza (activo → base/parado) se vuelve a pedir el mapa."""
        if self._last_state in ACTIVE_STATES and status.state not in ACTIVE_STATES:
            self._map_due = True
        self._last_state = status.state

    @callback
    def _maybe_poll_map(self, status: RobotStatus) -> None:
        """Pide el mapa si el robot está limpiando y no lo ha mandado él solo hace poco.

        El estado llega cada ~5 s y reinicia el temporizador de la consulta periódica, así que
        mientras limpia esa consulta no llega a ejecutarse: hay que pedirlo desde aquí. Con una
        zona el robot no manda el mapa por su cuenta, y sin esto no se veía ni su posición ni el
        recorrido hasta volver a la base.
        """
        if self._map_polling or self._closed or status.state not in ACTIVE_STATES:
            return
        updated = self.data.map_updated
        if updated is not None and dt_util.utcnow() - updated < MAP_POLL_WHILE_ACTIVE:
            return
        self._map_polling = True
        self.config_entry.async_create_background_task(
            self.hass, self._async_poll_map(), f"{DOMAIN} pedir mapa")

    async def _async_poll_map(self) -> None:
        try:
            # La trama que llega como respuesta ya actualiza el mapa (evento EVENT_MAP).
            await self.client.get_map(self.robot_id, force=True, timeout=10.0)
        except CongaError as err:
            _LOGGER.debug("No se pudo pedir el mapa mientras limpia (%s)", err)
        finally:
            self._map_polling = False

    def _need_map(self, status: RobotStatus | None) -> bool:
        if self.data.map is None or self._map_due:
            return True
        age = dt_util.utcnow() - (self.data.map_updated or dt_util.utc_from_timestamp(0))
        if status is not None and status.state == "cleaning":
            return age > MAP_STALE_WHILE_CLEANING  # normalmente llega por push cada ~10 s
        return age > MAP_REFRESH_IDLE

    async def _async_update_data(self) -> CongaData:
        data = self.data
        status: RobotStatus | None = None
        from_server = False
        device = data.device
        try:
            status = await self.client.get_status(self.robot_id)
        except CongaAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CongaError as err:
            _LOGGER.debug("El robot no devolvió el estado (%s); se usa el guardado en la nube", err)
            try:
                devices = await self.client.get_devices()
            except CongaAuthError as err2:
                raise ConfigEntryAuthFailed(str(err2)) from err2
            except CongaError as err2:
                if self.client.kicked and data.status is not None:
                    # Otra sesión (la app) tiene la cuenta. Se mantiene el último estado para que
                    # las entidades sigan disponibles: HA no manda órdenes a una entidad no
                    # disponible, y una orden es justo lo que recupera la sesión.
                    _LOGGER.debug("Sin sesión (otra sesión con la misma cuenta); se mantiene el último estado")
                    return replace(data, status_from_server=True)
                raise UpdateFailed(f"Sin conexión con la nube de Cecotec: {err2}") from err2
            device = next((d for d in devices if d.robot_id == self.robot_id), device)
            status = device.last_status if device else data.status
            from_server = True

        if status is not None:
            self._track_transition(status)
        data = replace(data, status=status, device=device, status_from_server=from_server)

        if not from_server and self._need_map(status):
            try:
                data = self._with_map(data, await self.client.get_map(self.robot_id))
            except CongaError as err:
                # Se mantiene el último mapa válido; se reintentará en la próxima consulta.
                _LOGGER.debug("No se pudo actualizar el mapa (%s); se conserva el anterior", err)
        if not from_server and self._need_time_sync():
            try:
                await self.async_sync_time()
            except CongaError as err:
                _LOGGER.debug("No se pudo poner en hora el robot (%s)", err)
        if not from_server and self._need_plans():
            try:
                plans = await self.client.get_plans(self.robot_id)
                data = replace(data, plans=plans, plans_updated=dt_util.utcnow())
            except CongaError as err:
                _LOGGER.debug("No se pudieron leer las programaciones (%s)", err)
        return data

    def _need_plans(self) -> bool:
        """Las programaciones se leen al arrancar y, como mucho, una vez por hora."""
        updated = self.data.plans_updated
        return updated is None or dt_util.utcnow() - updated > PLANS_REFRESH

    @staticmethod
    def _utc_offset() -> int:
        """Diferencia con UTC, en segundos, de la zona horaria configurada en HA."""
        offset = dt_util.now().utcoffset()
        return int(offset.total_seconds()) if offset else 0

    def _need_time_sync(self) -> bool:
        """Al arrancar, si cambia la hora (verano/invierno o zona de HA) y una vez al día."""
        if self._time_synced is None or self._time_offset != self._utc_offset():
            return True
        return dt_util.utcnow() - self._time_synced > TIME_SYNC_REFRESH

    async def async_sync_time(self) -> None:
        """Pone en hora el robot con la hora y la zona horaria de HA."""
        offset = self._utc_offset()
        await self.client.set_time(self.robot_id, now=dt_util.utcnow().timestamp(), utc_offset=offset)
        if self._time_offset is not None and self._time_offset != offset:
            _LOGGER.info("Cambio de hora: robot puesto en hora (UTC%+.1f h)", offset / 3600)
        else:
            _LOGGER.debug("Robot puesto en hora (UTC%+.1f h)", offset / 3600)
        self._time_offset = offset
        self._time_synced = dt_util.utcnow()

    async def async_refresh_plans(self) -> None:
        try:
            plans = await self.client.get_plans(self.robot_id)
        except CongaError as err:
            raise UpdateFailed(f"No se pudieron leer las programaciones: {err}") from err
        self.async_set_updated_data(replace(self.data, plans=plans, plans_updated=dt_util.utcnow()))

    # ------------------------------------------------------------------ acciones

    async def async_plans_action(self, coro: Any) -> None:
        """Ejecuta una acción de la librería que devuelve las programaciones releídas."""
        plans = await coro
        self.async_set_updated_data(replace(self.data, plans=list(plans), plans_updated=dt_util.utcnow()))

    async def async_rename_room(self, room_id: int, name: str) -> None:
        robot_map = await self.client.rename_room(self.robot_id, room_id, name)
        self.async_set_updated_data(self._with_map(self.data, robot_map))

    async def async_edit_rooms(self, coro: Any) -> None:
        """Divide o une estancias (``coro`` devuelve el mapa nuevo) y quita las entidades sobrantes."""
        before = {r.room_id for r in self.data.rooms}
        robot_map = await coro
        self.async_set_updated_data(self._with_map(self.data, robot_map))
        gone = before - {r.room_id for r in robot_map.rooms}
        if gone and robot_map.rooms:
            self._remove_room_entities(gone)

    @callback
    def add_room_removal_listener(self, listener: Callable[[set[int]], None]) -> Callable[[], None]:
        """Avisa a las plataformas de las estancias borradas, para que puedan volver a crearlas."""
        self._room_removal_listeners.append(listener)
        return lambda: self._room_removal_listeners.remove(listener)

    @callback
    def _remove_room_entities(self, room_ids: set[int]) -> None:
        registry = er.async_get(self.hass)
        for room_id in room_ids:
            for key in ROOM_ENTITY_KEYS:
                unique_id = f"{self.robot_id}_{key}_{room_id}"
                for domain in ("button", "text"):
                    if entity_id := registry.async_get_entity_id(domain, DOMAIN, unique_id):
                        registry.async_remove(entity_id)
        for listener in list(self._room_removal_listeners):
            listener(room_ids)

    async def async_refresh_map(self) -> None:
        self._map_due = True
        try:
            robot_map = await self.client.get_map(self.robot_id, force=True)
        except CongaError as err:
            raise UpdateFailed(f"No se pudo obtener el mapa: {err}") from err
        self.async_set_updated_data(self._with_map(self.data, robot_map))

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        if self._closed:
            return
        self._closed = True
        self._unsub_client()
        await self._store.async_save(self._cache_payload())
        await self.client.close()

    @property
    def username(self) -> str:
        return self.config_entry.data[CONF_USERNAME]


def _decode_cached_map(blob: str, map_id: int | None) -> RobotMap | None:
    robot_map = RobotMap.from_protobuf(zlib.decompress(base64.b64decode(blob)), map_id)
    return robot_map if robot_map.is_valid() else None


def _encode_map(robot_map: RobotMap) -> str:
    return base64.b64encode(zlib.compress(robot_map.raw, 6)).decode()
