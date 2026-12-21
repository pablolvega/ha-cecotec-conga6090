"""Cliente asíncrono de la nube 3irobotix de Cecotec (Conga 6090).

Toda la comunicación va por un único WebSocket (ver API.md):

* peticiones ``{"traceId", "method", "service", "content"}`` → respuestas con el mismo ``traceId``;
* avisos ``{"tag": "sweeper-transmit/to_bind", "content": {...}}`` del robot;
* tramas binarias con el mapa y la posición.

Ejemplo::

    async with aiohttp.ClientSession() as session:
        client = CongaClient(session, "correo@ejemplo.com", password)
        await client.connect()
        robot = (await client.get_devices())[0]
        print(await client.get_status(robot.robot_id))
        await client.close()
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import functools
import json
import logging
import random
import time
from collections.abc import AsyncIterator, Callable, Iterable
from typing import Any
from urllib.parse import urlencode

import aiohttp

from . import const
from .exceptions import (
    CongaApiError,
    CongaAuthError,
    CongaConnectionError,
    CongaError,
    CongaRobotError,
    CongaTimeoutError,
)
from .mapdata import FRAME_LIVE_MAP, FRAME_POSE, FRAME_SAVED_MAPS, Frame, Pose, RobotMap, Room, parse_frame
from .models import CleaningPlan, CleaningRecord, Device, RobotStatus, history_image_name, weekday_mask

_LOGGER = logging.getLogger(__name__)

# Eventos que reciben los listeners: (nombre, robot_id | None, datos)
EVENT_CONNECTED = "connected"
EVENT_DISCONNECTED = "disconnected"
EVENT_KICKED = "kicked"
EVENT_AUTH = "auth"
EVENT_STATUS = "status"
EVENT_MAP = "map"
EVENT_SAVED_MAPS = "saved_maps"
EVENT_POSE = "pose"
EVENT_PUSH = "push"
EVENT_PLANS = "plans"

Listener = Callable[[str, "int | None", Any], None]

# Dividir y unir estancias: la app espera hasta 20 s y luego vuelve a leer el mapa.
ROOM_EDIT_TIMEOUT = 20.0
ROOM_EDIT_MAP_DELAY = 2.0
ROOM_EDIT_MAP_TRIES = 5
MIN_ZONE_SIDE = 0.3  # m
ZONE_UNDOCK_TIMEOUT = 60.0  # s que se espera a que la limpieza previa a la zona salga de la base
ZONE_PAUSE_TIMEOUT = 10.0  # s que se espera a que esa limpieza quede en pausa
PREFERENCE_SETTLE = 1.5  # s entre set_preference y releer el estado

# Órdenes del usuario: pueden reconectar aunque se esté esperando tras un kick_out.
_USER_ACTION: contextvars.ContextVar[bool] = contextvars.ContextVar("conga6090_user_action", default=False)


def user_action(func: Callable[..., Any]) -> Callable[..., Any]:
    """Marca un método como orden del usuario (no una consulta periódica).

    Si la sesión está en pausa porque otra sesión de la misma cuenta (la app) nos echó, una
    orden sí reconecta en el momento: el usuario la ha pedido y espera que se cumpla.
    """
    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        if _USER_ACTION.get():  # orden dentro de otra orden: reintenta solo la de fuera
            return await func(*args, **kwargs)
        token = _USER_ACTION.set(True)
        try:
            try:
                return await func(*args, **kwargs)
            except CongaConnectionError as err:
                # La sesión cayó (expulsión, corte) justo al mandar la orden: se reintenta una vez
                # con una conexión nueva. connect() espera a que la vieja acabe de cerrarse.
                _LOGGER.debug("La orden %s falló por la conexión (%s); se reintenta una vez",
                              func.__name__, err)
                return await func(*args, **kwargs)
        finally:
            _USER_ACTION.reset(token)
    return wrapper


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _maybe_json(v: Any) -> Any:
    if isinstance(v, str) and v[:1] in ("{", "["):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


class CongaClient:
    """Cliente de la API. Una instancia = una conexión WebSocket = una sesión."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str | None = None,
        *,
        token: str | None = None,
        user_id: int | None = None,
        ws_url: str = const.DEFAULT_WS_URL,
        lang: str = const.DEFAULT_LANG,
        request_timeout: float = 10.0,
        robot_timeout: float = 15.0,
        min_query_interval: float = const.MIN_QUERY_INTERVAL,
        auto_reconnect: bool = False,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._token = token
        self._user_id = user_id
        self._ws_url = ws_url
        self._lang = lang or const.DEFAULT_LANG
        self._request_timeout = request_timeout
        self._robot_timeout = robot_timeout
        self._min_query_interval = min_query_interval
        self._auto_reconnect = auto_reconnect

        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._reader: asyncio.Task | None = None
        self._reconnect_task: asyncio.Task | None = None
        self._heartbeat: asyncio.Task | None = None
        self._kick_code: int | None = None  # contenido del último kick_out
        self._connect_lock = asyncio.Lock()
        self._closing = False
        self._authenticated = False
        self._kicked = False
        self._sessions = 0  # contador de WebSockets abiertos, para el log
        self._dying = False  # llegó un kick_out y el WebSocket aún no se ha cerrado
        self._kick_streak = 0  # expulsiones seguidas sin una sesión estable entre medias
        self._connected_at = 0.0
        self._retry_at = 0.0  # time.monotonic() antes del cual no se reconecta
        self._last_trace = 0
        self._pending: dict[str, asyncio.Future] = {}
        self._robot_waiters: list[tuple[int, str, asyncio.Future]] = []
        self._frame_waiters: list[tuple[int, int, asyncio.Future]] = []
        self._locked: set[int] = set()
        self._listeners: list[Listener] = []

        self.bind_list: list[int] = []
        self.status: dict[int, RobotStatus] = {}
        self.maps: dict[int, RobotMap] = {}
        self.poses: dict[int, Pose] = {}
        self._poses_since_map: dict[int, int] = {}
        self._status_at: dict[int, float] = {}
        self._map_at: dict[int, float] = {}
        self._room_prefs: dict[int, dict[int, dict[str, Any]]] = {}
        self.plans: dict[int, list[CleaningPlan]] = {}

    # ------------------------------------------------------------------ propiedades

    @property
    def token(self) -> str | None:
        """Token ``AUTH`` actual. Guárdalo (fuera de git) para no volver a pedir la contraseña."""
        return self._token

    @property
    def user_id(self) -> int | None:
        return self._user_id

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed and self._authenticated and not self._dying

    @property
    def kicked(self) -> bool:
        """True si la última desconexión fue un kick_out (otra sesión con la misma cuenta)."""
        return self._kicked and not self.connected

    @property
    def kick_streak(self) -> int:
        return self._kick_streak

    @property
    def retry_in(self) -> float:
        """Segundos que faltan para volver a intentar conectar (0 si ya se puede)."""
        return 0.0 if self.connected else max(0.0, self._retry_at - time.monotonic())

    def add_listener(self, listener: Listener) -> Callable[[], None]:
        """Registra ``listener(evento, robot_id, datos)``. Devuelve una función para quitarlo."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def _emit(self, event: str, robot_id: int | None, data: Any = None) -> None:
        for listener in list(self._listeners):
            try:
                listener(event, robot_id, data)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error en un listener de %s", event)

    # ------------------------------------------------------------------ descubrimiento

    @staticmethod
    async def discover(session: aiohttp.ClientSession, timeout: float = 10.0) -> list[str]:
        """Pregunta al servidor OTA las URL de los servicios (la primera es el WebSocket)."""
        body = {
            "robotType": "sweeper",
            "factoryId": const.FACTORY_ID,
            "packageVersions": [{"packageType": "android", "version": const.APP_VERSION_CODE}],
            "projectType": const.PROJECT_TYPE,
            "versionCode": const.APP_VERSION_CODE,
            "versionName": const.APP_VERSION_NAME,
        }
        async with session.post(const.DISCOVERY_URL, json=body,
                                timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            data = await resp.json(content_type=None)
        return list((data.get("result") or {}).get("targetUrls") or [])

    # ------------------------------------------------------------------ conexión

    async def connect(self) -> None:
        """Abre el WebSocket y se autentica (primero con token, si no con contraseña)."""
        async with self._connect_lock:
            if self.connected:
                return
            self._closing = False
            await self._drop_stale_ws()
            await self._open()
            try:
                await self._authenticate()
            except BaseException:
                await self._close_ws()
                raise
            self._kicked = False
            self._retry_at = 0.0
            self._connected_at = time.monotonic()
            self._heartbeat = asyncio.create_task(self._heartbeat_loop(self._ws), name="conga6090-heartbeat")
            self._emit(EVENT_CONNECTED, None)

    async def _drop_stale_ws(self) -> None:
        """Si queda un WebSocket sin sesión válida (tras un kick_out), espera a que se cierre.

        Abrir otra sesión con la vieja aún viva hace que el servidor eche a una de las dos.
        """
        if self._ws is None:
            return
        for _ in range(30):  # hasta 3 s: el servidor cierra justo después del kick_out
            if self._ws is None:
                return
            await asyncio.sleep(0.1)
        _LOGGER.debug("El WebSocket expulsado no se cierra solo; se cierra desde aquí")
        await self._close_ws()

    async def close(self) -> None:
        self._closing = True
        if self._reconnect_task:
            self._reconnect_task.cancel()
            self._reconnect_task = None
        await self._close_ws()

    async def __aenter__(self) -> CongaClient:
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _open(self) -> None:
        try:
            self._ws = await self._session.ws_connect(
                self._ws_url, heartbeat=None, autoping=True, max_msg_size=16 * 1024 * 1024,
                timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
            )
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise CongaConnectionError(f"no se pudo conectar a {self._ws_url}: {err}") from err
        self._authenticated = False
        self._dying = False
        self._locked.clear()
        self._sessions += 1
        _LOGGER.debug("Sesión %d: WebSocket abierto", self._sessions)
        self._reader = asyncio.create_task(self._read_loop(self._ws), name="conga6090-reader")

    def _stop_heartbeat(self) -> None:
        if self._heartbeat is not None and self._heartbeat is not asyncio.current_task():
            self._heartbeat.cancel()
        self._heartbeat = None

    async def _heartbeat_loop(self, ws: aiohttp.ClientWebSocketResponse | None) -> None:
        """Latido de la app (``heart-beat`` cada 15 s). Sin él el servidor echa con kick_out 1."""
        msg = _dumps({"traceId": "0", "method": "", "service": const.SVC_HEART_BEAT, "content": ""})
        while ws is not None and ws is self._ws and not ws.closed:
            await asyncio.sleep(const.HEARTBEAT_INTERVAL)
            if ws is not self._ws or ws.closed:
                return
            try:
                await ws.send_str(msg)
            except (aiohttp.ClientError, ConnectionResetError, RuntimeError) as err:
                _LOGGER.debug("No se pudo mandar el latido: %s", err)
                return

    async def _close_ws(self) -> None:
        ws, reader = self._ws, self._reader
        if ws is not None:
            _LOGGER.debug("Sesión %d: se cierra el WebSocket desde el cliente", self._sessions)
        self._ws = None
        self._stop_heartbeat()
        self._authenticated = False
        self._dying = False
        if ws is not None and not ws.closed:
            with contextlib.suppress(Exception):
                await ws.close()
        if reader is not None and reader is not asyncio.current_task():
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader
        self._fail_all(CongaConnectionError("conexión cerrada"))

    async def _ensure_connected(self) -> None:
        if self.connected:
            return
        if self._dying and not _USER_ACTION.get():
            raise CongaConnectionError("sesión cerrada por el servidor; se reintentará enseguida")
        wait = self._retry_at - time.monotonic()
        if wait > 0 and not _USER_ACTION.get():
            # Tras un corte o un kick_out las consultas no reconectan enseguida, para no
            # pelearse con otra sesión de la misma cuenta. Las órdenes del usuario sí.
            who = " (otra sesión con la misma cuenta, ¿la app?)" if self._kicked else ""
            raise CongaConnectionError(f"sin conexión{who}; se reintentará en {wait:.0f} s")
        await self.connect()

    def _fail_all(self, err: Exception) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(err)
        self._pending.clear()
        for *_, fut in self._robot_waiters + self._frame_waiters:
            if not fut.done():
                fut.set_exception(err)
        self._robot_waiters.clear()
        self._frame_waiters.clear()

    async def _read_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        reason = "cerrado por el servidor"
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        self._handle_text(json.loads(msg.data))
                    except ValueError:
                        _LOGGER.debug("Mensaje de texto no JSON: %.100s", msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await self._handle_binary(msg.data)
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    reason = f"error: {ws.exception()}"
                    break
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            reason = f"error: {err}"
            _LOGGER.exception("Error leyendo el WebSocket")
        if ws is self._ws:
            self._on_disconnect(reason)

    def _on_disconnect(self, reason: str) -> None:
        if self._kick_code is not None:
            reason += f", kick_out {self._kick_code}: {const.KICK_REASONS.get(self._kick_code, 'motivo desconocido')}"
            self._kick_code = None
        _LOGGER.info("Desconectado de la nube de Cecotec (%s) [sesión %d]", reason, self._sessions)
        self._ws = None
        self._stop_heartbeat()
        self._authenticated = False
        self._dying = False
        self._locked.clear()
        self._fail_all(CongaConnectionError(f"conexión cerrada ({reason})"))
        delay = self._kick_delay() if self._kicked else const.RECONNECT_MIN_DELAY
        self._retry_at = time.monotonic() + delay
        self._emit(EVENT_DISCONNECTED, None, reason)
        if self._auto_reconnect and not self._closing and self._reconnect_task is None:
            self._reconnect_task = asyncio.create_task(self._reconnect_loop(), name="conga6090-reconnect")

    def _kick_delay(self) -> float:
        """Espera tras un kick_out: crece con cada expulsión seguida.

        La app oficial vuelve a conectarse en cuanto la echan, así que si está abierta cada
        reconexión nuestra acaba en otra expulsión. Doblando la espera (1, 2, 4… min, hasta
        ``KICK_MAX_DELAY``) dejamos de pelear; una sesión que dura ``KICK_STABLE_AFTER`` s
        pone la cuenta a cero.
        """
        if self._connected_at and time.monotonic() - self._connected_at >= const.KICK_STABLE_AFTER:
            self._kick_streak = 0
        self._kick_streak += 1
        return min(const.RECONNECT_AFTER_KICK * 2 ** (self._kick_streak - 1), const.KICK_MAX_DELAY)

    async def _reconnect_loop(self) -> None:
        delay = const.RECONNECT_MIN_DELAY
        try:
            while not self._closing and not self.connected:
                await asyncio.sleep(max(delay, self._retry_at - time.monotonic()))
                if self._retry_at > time.monotonic():
                    # Otra expulsión mientras se esperaba (tras reconectar con una orden): manda
                    # la espera nueva. Sin esto se reconectaba al momento y se peleaba con la app.
                    delay = const.RECONNECT_MIN_DELAY
                    continue
                try:
                    if not self.connected:  # una orden del usuario puede haber reconectado ya
                        await self.connect()
                        _LOGGER.info("Reconectado a la nube de Cecotec")
                    return
                except CongaAuthError:
                    _LOGGER.error("Reconexión rechazada: credenciales no válidas")
                    return
                except CongaError as err:
                    _LOGGER.debug("Reconexión fallida: %s", err)
                    delay = min(delay * 2, const.RECONNECT_MAX_DELAY)
                    self._retry_at = time.monotonic() + delay
        finally:
            self._reconnect_task = None

    # ------------------------------------------------------------------ mensajes entrantes

    def _handle_text(self, o: dict[str, Any]) -> None:
        tag = o.get("tag")
        if tag == const.TAG_KICK_OUT:
            try:
                self._kick_code = int(str(o.get("content")).strip())
            except ValueError:
                self._kick_code = None
            # La sesión ya no vale aunque el WebSocket siga abierto unos instantes.
            self._dying = True
            if self._kick_code in (const.KICK_NO_HEARTBEAT, const.KICK_NOT_LOGGED_IN, const.KICK_NO_SESSION):
                # No es otra sesión: la app reconecta en el momento y nosotros también.
                _LOGGER.debug("El servidor ha cerrado la sesión (kick_out %s: %s); se reconecta",
                              self._kick_code, const.KICK_REASONS[self._kick_code])
                return
            first = self._kick_streak == 0 or (
                self._connected_at and time.monotonic() - self._connected_at >= const.KICK_STABLE_AFTER)
            # Solo se avisa de la primera expulsión de una racha; el resto va a debug.
            _LOGGER.log(logging.WARNING if first else logging.DEBUG,
                        "El servidor ha cerrado la sesión (kick_out): otra sesión con la misma cuenta "
                        "(¿la app abierta?). Se esperará antes de reconectar")
            self._kicked = True
            self._emit(EVENT_KICKED, None)
            return
        if tag is not None:
            content = _maybe_json(o.get("content"))
            if isinstance(content, dict):
                self._handle_push(content)
            return
        trace = str(o.get("traceId", ""))
        fut = self._pending.pop(trace, None)
        if fut is None or fut.done():
            return
        code = o.get("code")
        if code not in (0, "0", None):
            fut.set_exception(CongaApiError(str(o.get("service", "")), int(code), str(o.get("msg") or "")))
        else:
            fut.set_result(o.get("result"))

    def _handle_push(self, c: dict[str, Any]) -> None:
        control = c.get("control")
        if _LOGGER.isEnabledFor(logging.DEBUG) and control not in ("lock_device",):
            _LOGGER.debug("Aviso del robot: %.400s", json.dumps(c, ensure_ascii=False))
        try:
            robot_id = int(c.get("did"))
        except (TypeError, ValueError):
            robot_id = None
        if control in ("status", "get_status") and "workMode" in c and robot_id is not None:
            st = RobotStatus.from_push(c, robot_id)
            self.status[robot_id] = st
            self._status_at[robot_id] = time.monotonic()
            self._emit(EVENT_STATUS, robot_id, st)
        elif control == "getOrder6090" and robot_id is not None:
            orders = [o for o in c.get("orders") or [] if isinstance(o, dict)]
            self._room_prefs[robot_id] = _prefs_from_orders(orders)
            self.plans[robot_id] = [CleaningPlan.from_order(o) for o in orders]
            self._emit(EVENT_PLANS, robot_id, self.plans[robot_id])
        for item in list(self._robot_waiters):
            rid, ctl, fut = item
            if ctl == control and (robot_id is None or rid == robot_id):
                self._robot_waiters.remove(item)
                if not fut.done():
                    fut.set_result(c)
        self._emit(EVENT_PUSH, robot_id, c)

    async def _handle_binary(self, data: bytes) -> None:
        try:
            # Un mapa con todo el recorrido tarda decenas de ms en decodificarse (más en una
            # Raspberry Pi): se hace en un hilo para no bloquear el bucle de eventos.
            frame = parse_frame(data) if len(data) < 4096 else await asyncio.to_thread(parse_frame, data)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Trama binaria no reconocida (%s bytes): %s", len(data), err)
            return
        rid = frame.robot_id
        if frame.type == FRAME_POSE and frame.pose:
            self.poses[rid] = frame.pose
            self._poses_since_map[rid] = self._poses_since_map.get(rid, 0) + 1
            self._emit(EVENT_POSE, rid, frame.pose)
        elif frame.type == FRAME_LIVE_MAP and frame.maps:
            m = frame.maps[0]
            _LOGGER.debug("Mapa en vivo: %d puntos de recorrido, robot %s, %d posiciones sueltas desde el anterior",
                          len(m.path), m.robot, self._poses_since_map.pop(rid, 0))
            if m.is_valid():
                self.maps[rid] = m
                self._map_at[rid] = time.monotonic()
                self._emit(EVENT_MAP, rid, m)
            else:
                _LOGGER.debug("Mapa en vivo vacío o incompleto: se ignora")
        elif frame.type == FRAME_SAVED_MAPS:
            self._emit(EVENT_SAVED_MAPS, rid, frame.maps)
        for item in list(self._frame_waiters):
            wrid, ftype, fut = item
            if wrid == rid and ftype == frame.type:
                self._frame_waiters.remove(item)
                if not fut.done():
                    fut.set_result(frame)

    # ------------------------------------------------------------------ peticiones

    def _next_trace(self) -> str:
        now = int(time.time() * 1000)
        self._last_trace = max(now, self._last_trace + 1)
        return str(self._last_trace)

    async def request(self, method: str, service: str, content: Any = None, *,
                      timeout: float | None = None, _auth: bool = False) -> Any:
        """Envía una petición y devuelve ``result``. Lanza ``CongaApiError`` si ``code != 0``."""
        if not _auth:
            await self._ensure_connected()
        ws = self._ws
        if ws is None or ws.closed:
            raise CongaConnectionError("sin conexión")
        trace = self._next_trace()
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[trace] = fut
        msg = {"traceId": trace, "method": method, "service": service,
               "content": "" if content is None else _dumps(content)}
        try:
            await ws.send_str(_dumps(msg))
            return await asyncio.wait_for(fut, timeout or self._request_timeout)
        except asyncio.TimeoutError as err:
            raise CongaTimeoutError(f"{service}: sin respuesta del servidor") from err
        except (aiohttp.ClientError, ConnectionResetError) as err:
            raise CongaConnectionError(str(err)) from err
        finally:
            self._pending.pop(trace, None)

    # ------------------------------------------------------------------ autenticación

    async def _authenticate(self) -> None:
        if self._token and self._user_id:
            try:
                result = await self.request("POST", const.SVC_LOGIN_TOKEN, {
                    "factoryId": str(const.FACTORY_ID),
                    "token": self._token,
                    "userId": int(self._user_id),
                    "lang": self._lang,
                    "versionCode": const.APP_VERSION_CODE,
                    "versionName": const.APP_VERSION_NAME,
                }, _auth=True)
                self._apply_login(result)
                _LOGGER.debug("Sesión %d: login con token", self._sessions)
                return
            except CongaApiError as err:
                _LOGGER.info("Token rechazado (%s); se intentará con la contraseña", err)
                self._token = None
        if not self._password:
            raise CongaAuthError("hace falta la contraseña (no hay token válido)")
        try:
            result = await self.request("POST", const.SVC_LOGIN, {
                "lang": self._lang,
                "password": self._password,
                "userId": 0,
                "username": self._username,
                "factoryId": const.FACTORY_ID,
                "packageVersions": [{"packageType": "android", "version": const.APP_VERSION_CODE}],
                "projectType": const.PROJECT_TYPE,
                "versionCode": const.APP_VERSION_CODE,
                "versionName": const.APP_VERSION_NAME,
            }, _auth=True)
        except CongaApiError as err:
            raise CongaAuthError(f"login rechazado: {err}") from err
        self._apply_login(result)
        _LOGGER.debug("Sesión %d: login con contraseña", self._sessions)

    def _apply_login(self, result: Any) -> None:
        if not isinstance(result, dict):
            raise CongaAuthError("respuesta de login inesperada")
        data = result.get("data") or {}
        token = data.get("AUTH")
        if token:
            self._token = token
        if result.get("id") is not None:
            self._user_id = int(result["id"])
        self.bind_list = _parse_id_list(data.get("BIND_LIST"))
        if not self._token or not self._user_id:
            raise CongaAuthError("el login no devolvió token o usuario")
        self._authenticated = True
        self._emit(EVENT_AUTH, None, {"token": self._token, "user_id": self._user_id})

    # ------------------------------------------------------------------ cuenta y robots

    async def get_devices(self) -> list[Device]:
        result = _maybe_json(await self.request("GET", const.SVC_USER_BIND, None))
        return [Device.from_bind(d) for d in result or [] if isinstance(d, dict)]

    @user_action
    async def get_history(self, robot_id: int, days: int = 60) -> list[CleaningRecord]:
        end = int(time.time() * 1000)
        query = urlencode({"endTime": end, "page": 1, "pageSize": 2000, "robotId": robot_id,
                           "beginTime": end - days * 86_400_000})
        result = await self.request("GET", f"{const.SVC_HISTORY}?{query}", None)
        result = _maybe_json(result)
        rows = _maybe_json((result or {}).get("data")) or []
        return sorted((CleaningRecord.from_api(r) for r in rows if isinstance(r, dict)),
                      key=lambda r: r.begin, reverse=True)

    @staticmethod
    def history_image_url(record: CleaningRecord | str) -> str:
        path = record if isinstance(record, str) else record.image_path
        return f"{const.DEFAULT_HISTORY_IMAGE_URL}?{urlencode({'name': path})}"

    @staticmethod
    def is_history_image(robot_id: int, path: str) -> bool:
        """``path`` es una imagen del historial de ese robot (y no otra ruta cualquiera)."""
        path = history_image_name(path)
        return (path.startswith(const.HISTORY_IMAGE_PREFIX) and path.endswith(".png") and ".." not in path
                and f"/{robot_id}/" in path and "?" not in path and "#" not in path)

    @staticmethod
    def image_type(data: bytes) -> str | None:
        """Tipo MIME de una imagen por sus primeros bytes (None si no es una imagen)."""
        if data.startswith(b"\x89PNG"):
            return "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        return None

    async def get_history_image(self, robot_id: int, path: str) -> bytes:
        """Imagen (PNG) del mapa de una limpieza del historial (``CleaningRecord.image_path``).

        El servidor de imágenes no pide autenticación; no cuenta como consulta al robot.
        """
        path = history_image_name(path)
        if not self.is_history_image(robot_id, path):
            raise CongaError(f"imagen del historial no válida: {path!r}")
        url = self.history_image_url(path)
        try:
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=self._request_timeout)) as resp:
                data = await resp.read()
                status, ctype = resp.status, resp.headers.get("Content-Type", "")
                disposition = resp.headers.get("Content-Disposition", "")
        except asyncio.TimeoutError as err:
            raise CongaError(f"imagen del historial: el servidor no contesta ({url.split('?')[0]})") from err
        except aiohttp.ClientError as err:
            raise CongaError(f"imagen del historial: {type(err).__name__}: {err}") from err
        if status != 200 or self.image_type(data) is None:
            # Para averiguar el formato: el archivo entero en el log (depuración temporal).
            _LOGGER.warning("Imagen del historial que no es una imagen: HTTP %s, Content-Type %r, "
                            "Content-Disposition %r, %d bytes, base64: %s", status, ctype, disposition,
                            len(data), base64.b64encode(data[:300_000]).decode())
            raise CongaError(f"imagen del historial: HTTP {status}, {ctype or 'sin tipo'}, "
                             f"{len(data)} bytes, empieza por {data[:16].hex(' ')}")
        return data

    # ------------------------------------------------------------------ comandos al robot

    async def send_to_robot(self, robot_id: int, control: str, data: dict[str, Any] | None = None, *,
                            wait: bool = True, timeout: float | None = None) -> dict[str, Any] | None:
        """Envía un comando ``to_bind``. Si ``wait``, espera la respuesta del robot."""
        await self._ensure_connected()
        if control != "lock_device":
            await self._ensure_locked(robot_id)
        fut = None
        if wait:
            fut = asyncio.get_running_loop().create_future()
            waiter = (robot_id, control, fut)
            self._robot_waiters.append(waiter)
        try:
            await self.request("POST", const.SVC_TO_BIND, {
                "clientType": "ROBOT",
                "data": {"control": control, **(data or {})},
                "targets": [robot_id],
            })
            if fut is None:
                return None
            try:
                reply = await asyncio.wait_for(fut, timeout or self._robot_timeout)
            except asyncio.TimeoutError as err:
                raise CongaTimeoutError(f"el robot no respondió a {control}") from err
        finally:
            if fut is not None and waiter in self._robot_waiters:
                self._robot_waiters.remove(waiter)
        result = reply.get("result")
        if isinstance(result, int) and result != 0:
            raise CongaRobotError(control, result)
        return reply

    async def _ensure_locked(self, robot_id: int) -> None:
        """La app manda ``lock_device`` antes de usar el robot; lo imitamos una vez por conexión."""
        if robot_id in self._locked or self._user_id is None:
            return
        self._locked.add(robot_id)
        try:
            await self.send_to_robot(robot_id, "lock_device", {"userid": int(self._user_id)}, timeout=5)
        except CongaError as err:
            _LOGGER.debug("lock_device sin respuesta: %s", err)

    def _throttled(self, stamps: dict[int, float], robot_id: int) -> bool:
        at = stamps.get(robot_id)
        return at is not None and time.monotonic() - at < self._min_query_interval

    async def get_status(self, robot_id: int, *, force: bool = False) -> RobotStatus:
        """Estado del robot. Si hay uno de hace menos de ``min_query_interval`` s, lo reutiliza."""
        if not force and robot_id in self.status and self._throttled(self._status_at, robot_id):
            return self.status[robot_id]
        self._status_at[robot_id] = time.monotonic()
        reply = await self.send_to_robot(robot_id, "get_status", dict(const.DEVICE_CTRL_BASE))
        if reply and "workMode" in reply:
            st = RobotStatus.from_push(reply, robot_id)
            self.status[robot_id] = st
            return st
        if robot_id in self.status:
            return self.status[robot_id]
        raise CongaError("el robot no devolvió estado")

    async def get_map(self, robot_id: int, *, force: bool = False, timeout: float = 20.0) -> RobotMap:
        """Mapa en vivo (con estancias). Solo devuelve mapas válidos; si no llega, lanza error."""
        if not force and robot_id in self.maps and self._throttled(self._map_at, robot_id):
            return self.maps[robot_id]
        self._map_at.setdefault(robot_id, 0.0)
        frame = await self._request_frame(robot_id, FRAME_LIVE_MAP, "get_map", {
            "start_index": 0, "end_index": 0, "taskid": 0, "mask": 1, "mapid": 0, "type": 0,
            "maplist": None,
        }, timeout)
        m = frame.maps[0] if frame.maps else None
        if m is None or not m.is_valid():
            raise CongaError("el robot envió un mapa vacío")
        self.maps[robot_id] = m
        self._map_at[robot_id] = time.monotonic()
        return m

    async def get_saved_maps(self, robot_id: int, map_ids: Iterable[int], *, timeout: float = 20.0) -> list[RobotMap]:
        """Mapas guardados (memoria) por id."""
        frame = await self._request_frame(robot_id, FRAME_SAVED_MAPS, "getMapAll", {
            "start_index": 0, "end_index": 0, "taskid": 0, "mask": 0, "mapid": 0, "type": 0,
            "maplist": [{"map_id": int(i)} for i in map_ids],
        }, timeout)
        return [m for m in frame.maps if m.is_valid()]

    async def _request_frame(self, robot_id: int, ftype: int, control: str, data: dict[str, Any],
                             timeout: float) -> Frame:
        await self._ensure_connected()
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        waiter = (robot_id, ftype, fut)
        self._frame_waiters.append(waiter)
        try:
            await self.send_to_robot(robot_id, control, data, wait=False)
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as err:
            raise CongaTimeoutError(f"el robot no envió el mapa ({control})") from err
        finally:
            if waiter in self._frame_waiters:
                self._frame_waiters.remove(waiter)

    async def get_rooms(self, robot_id: int) -> list[Room]:
        m = self.maps.get(robot_id) or await self.get_map(robot_id)
        return m.rooms

    async def get_room_preferences(self, robot_id: int) -> dict[int, dict[str, Any]]:
        """Potencia/agua/doble pasada por estancia, copiadas de las programaciones del robot."""
        if robot_id not in self._room_prefs:
            await self.send_to_robot(robot_id, "getOrder6090", dict(const.DEVICE_CTRL_BASE))
        return self._room_prefs.get(robot_id, {})

    async def get_plans(self, robot_id: int) -> list[CleaningPlan]:
        """Programaciones del robot (``getOrder6090``, API.md §7.2)."""
        await self.send_to_robot(robot_id, "getOrder6090", dict(const.DEVICE_CTRL_BASE))
        return self.plans.get(robot_id, [])

    async def _plan(self, robot_id: int, plan_id: int) -> CleaningPlan:
        plans = self.plans.get(robot_id)
        if plans is None:
            plans = await self.get_plans(robot_id)
        plan = next((p for p in plans if p.plan_id == int(plan_id)), None)
        if plan is None:
            valid = ", ".join(f"{p.plan_id} ({p.name})" for p in plans) or "ninguna"
            raise CongaError(f"programación desconocida: {plan_id}. Existentes: {valid}")
        return plan

    @user_action
    async def save_plan(self, robot_id: int, *, name: str, minute_of_day: int, days: Iterable[int],
                        room_ids: Iterable[int] | None = None, plan_id: int | None = None,
                        enabled: bool = True, repeat: bool = True, wind_power: int | None = None,
                        water_level: int | None = None, twice_clean: bool | None = None,
                        room_settings: dict[int, dict[str, Any]] | None = None,
                        ) -> list[CleaningPlan]:
        """Crea (``plan_id`` None) o reemplaza una programación con ``setOrder6090`` (API.md §7.3).

        ``days``: 0 = lunes … 6 = domingo. ``room_ids`` None = todas las estancias del mapa.
        ``room_settings``: ajustes de cada estancia, ``{id: {"wind_power", "water_level",
        "twice_clean", "clean_mode", "carpet_boost"}}`` (cada clave opcional), como la app en la
        pantalla de la programación.
        Mandan sobre ``wind_power``/``water_level``/``twice_clean``, que valen para el resto.
        Devuelve las programaciones releídas del robot.
        """
        robot_map = self.maps.get(robot_id) or await self.get_map(robot_id)
        rooms = robot_map.rooms
        by_id = {r.room_id: r for r in rooms}
        if room_ids is None:
            selected = rooms
        else:
            ids = [int(i) for i in room_ids]
            unknown = [i for i in ids if i not in by_id]
            if unknown:
                valid = ", ".join(f"{r.room_id} ({r.name})" for r in rooms)
                raise CongaError(f"estancias desconocidas: {unknown}. Válidas: {valid}")
            selected = [by_id[i] for i in dict.fromkeys(ids)]
        if not selected:
            raise CongaError("la programación necesita al menos una estancia")
        mask = weekday_mask(days)
        if repeat and not mask:
            raise CongaError("una programación que se repite necesita al menos un día")
        if not 0 <= int(minute_of_day) < 24 * 60:
            raise CongaError(f"hora fuera de rango: {minute_of_day} min")
        try:
            prefs = await self.get_room_preferences(robot_id)
        except CongaError:
            prefs = {}
        prefs = apply_room_settings(prefs, room_settings, [r.room_id for r in selected], wind_power=wind_power,
                                    water_level=water_level, twice_clean=twice_clean)
        order = build_plan_order(
            selected, prefs, name=name, minute_of_day=int(minute_of_day), weekday=mask,
            map_id=int(robot_map.map_id or robot_map.head.get("mapHeadId") or 0),
            plan_id=int(plan_id) if plan_id is not None else int(time.time()),
            enabled=enabled, repeat=repeat)
        await self.send_to_robot(robot_id, "setOrder6090", {"order": order})
        return await self.get_plans(robot_id)

    @user_action
    async def set_plan_enabled(self, robot_id: int, plan_id: int, enabled: bool) -> list[CleaningPlan]:
        """Activa o desactiva una programación: la app reenvía la orden entera con ``enable`` cambiado."""
        plan = await self._plan(robot_id, plan_id)
        order = {**plan_order_template(), **plan.raw, "enable": int(bool(enabled))}
        await self.send_to_robot(robot_id, "setOrder6090", {"order": order})
        return await self.get_plans(robot_id)

    @user_action
    async def delete_plan(self, robot_id: int, plan_id: int) -> list[CleaningPlan]:
        """Borra una programación (``deleteOrder6090``)."""
        plan = await self._plan(robot_id, plan_id)
        await self.send_to_robot(robot_id, "deleteOrder6090", {"orderid": plan.plan_id})
        return await self.get_plans(robot_id)

    @user_action
    async def rename_room(self, robot_id: int, room_id: int, name: str) -> RobotMap:
        """Cambia el nombre de una estancia en el robot (``setPlanData6090``, API.md §7.4).

        La app reenvía el plan del mapa entero (estancias y paredes virtuales). Como la conversión
        de paredes y zonas prohibidas no está verificada, se rechaza si el mapa tiene alguna, para
        no borrarlas. Devuelve el mapa releído.
        """
        name = (name or "").strip()
        if not name:
            raise CongaError("el nombre no puede estar vacío")
        if len(name) > 30:
            raise CongaError("el nombre no puede tener más de 30 caracteres")
        robot_map = await self.get_map(robot_id, force=True)
        if _clean_zones_only(robot_map):
            # Zonas de limpieza que quedan guardadas tras clean_zones: se quitan antes.
            robot_map = await self.clear_zones(robot_id)
        payload = build_map_plan(robot_map, {int(room_id): name})
        await self.send_to_robot(robot_id, "setPlanData6090", payload)
        return await self.get_map(robot_id, force=True)

    @user_action
    async def split_room(self, robot_id: int, start: tuple[float, float], end: tuple[float, float],
                         room_id: int | None = None) -> RobotMap:
        """Divide una estancia en dos con una línea (``splitRoom``, API.md §7.5).

        ``start`` y ``end`` van en metros del mapa. La línea se prolonga hasta el borde de la
        estancia, como hace la app. Sin ``room_id`` se usa la estancia que cruza la línea.
        Devuelve el mapa releído, ya con las dos estancias.
        """
        robot_map = await self.get_map(robot_id, force=True)
        try:
            room_id, p0, p1 = robot_map.split_line(start, end, room_id)
        except ValueError as err:
            raise CongaError(str(err)) from err
        return await self._edit_rooms(robot_id, robot_map, "splitRoom", {
            "mapId": _map_head_id(robot_map), "roomId": int(room_id),
            "startX": round(p0[0], 3), "startY": round(p0[1], 3),
            "endX": round(p1[0], 3), "endY": round(p1[1], 3),
        })

    @user_action
    async def merge_rooms(self, robot_id: int, room_ids: Iterable[int]) -> RobotMap:
        """Une estancias vecinas en una (``mergeRooms``, API.md §7.5). Devuelve el mapa releído."""
        ids = list(dict.fromkeys(int(i) for i in room_ids))
        if len(ids) < 2:
            raise CongaError("indica al menos dos estancias")
        robot_map = await self.get_map(robot_id, force=True)
        neighbours = robot_map.room_neighbours()
        unknown = [i for i in ids if i not in neighbours]
        if unknown:
            valid = ", ".join(f"{r.room_id} ({r.name})" for r in robot_map.rooms)
            raise CongaError(f"estancias desconocidas: {unknown}. Válidas: {valid}")
        # Tienen que formar un bloque: cada una toca a alguna de las otras.
        reached, todo = {ids[0]}, [ids[0]]
        while todo:
            for other in neighbours[todo.pop()] & set(ids) - reached:
                reached.add(other)
                todo.append(other)
        if reached != set(ids):
            raise CongaError("solo se pueden unir estancias que se tocan")
        return await self._edit_rooms(robot_id, robot_map, "mergeRooms", {
            "mapId": _map_head_id(robot_map), "roomsId": [sorted(ids)],
        })

    async def _edit_rooms(self, robot_id: int, robot_map: RobotMap, control: str,
                          data: dict[str, Any]) -> RobotMap:
        """Manda ``splitRoom``/``mergeRooms`` y relee el mapa hasta ver las estancias nuevas.

        Si el robot no contesta al comando, se mira igualmente el mapa: lo que cuenta es el cambio.
        """
        before = {r.room_id for r in robot_map.rooms}
        answered = True
        try:
            await self.send_to_robot(robot_id, control, data, timeout=ROOM_EDIT_TIMEOUT)
        except CongaTimeoutError:
            answered = False
        for _ in range(ROOM_EDIT_MAP_TRIES):
            await asyncio.sleep(ROOM_EDIT_MAP_DELAY)
            try:
                robot_map = await self.get_map(robot_id, force=True)
            except CongaError as err:
                _LOGGER.debug("Mapa tras editar estancias: %s", err)
                continue
            if {r.room_id for r in robot_map.rooms} != before:
                return robot_map
        if not answered:
            raise CongaTimeoutError(f"el robot no respondió a {control}")
        _LOGGER.warning("El robot aceptó %s pero las estancias del mapa siguen igual", control)
        return robot_map

    @user_action
    async def clean_zones(self, robot_id: int, zones: Iterable[Iterable[float]], *,
                          twice_clean: bool = False) -> None:
        """Limpia una o varias zonas rectangulares, como la pantalla de zonas de la app.

        Cada zona es ``(x1, y1, x2, y2)`` en metros del mapa (dos esquinas opuestas). Primero se
        guardan en el robot con ``set_area`` y luego se arranca con ``set_mode`` tipo 6
        (API.md §7.6).
        """
        areas = []
        for zone in zones:
            vals = [float(v) for v in zone]
            if len(vals) != 4:
                raise CongaError(f"zona no válida: {vals}; hace falta [x1, y1, x2, y2]")
            x1, x2 = sorted((vals[0], vals[2]))
            y1, y2 = sorted((vals[1], vals[3]))
            if x2 - x1 < MIN_ZONE_SIDE or y2 - y1 < MIN_ZONE_SIDE:
                raise CongaError(f"zona demasiado pequeña: lados de al menos {MIN_ZONE_SIDE} m")
            areas.append(build_zone_area(zone_id(), (x1, y1, x2, y2), twice_clean=twice_clean))
        if not areas:
            raise CongaError("no hay zonas que limpiar")
        robot_map = self.maps.get(robot_id) or await self.get_map(robot_id)
        status = await self.get_status(robot_id, force=True)
        if status.work_mode not in const.WORK_MODES_ZONE_START:
            await self._pause_in_room(robot_id, robot_map, areas)
        await self.send_to_robot(robot_id, "set_area", {
            "map_head_id": _map_head_id(robot_map), "clean_plan_id": 0,
            "VirwallCount": len(areas), "virwallList": areas,
        })
        await self.set_mode(robot_id, const.MODE_TYPE_ZONE, const.MODE_VALUE_START)

    async def _pause_in_room(self, robot_id: int, robot_map: RobotMap, areas: list[dict[str, Any]]) -> None:
        """Deja el robot con una limpieza en pausa, el único estado desde el que arranca una zona.

        Parado (workMode 0), en la base o fuera, el robot acepta ``set_area`` y ``set_mode`` 6
        pero no limpia (API.md §7.6). Se empieza a limpiar la estancia de la primera zona y se
        pausa en cuanto sale de la base: en pausa sobre la base vuelve a 0 al momento.
        """
        pts = areas[0]["PointList"]
        cx = sum(float(p["PointX"]) for p in pts) / len(pts)
        cy = sum(float(p["PointY"]) for p in pts) / len(pts)
        room = robot_map.room_at(cx, cy)
        if room is None:
            rooms = robot_map.rooms
            if not rooms:
                raise CongaError("el mapa no tiene estancias: no se puede preparar la zona")
            room = rooms[0].room_id
        _LOGGER.debug("Zona: se arranca y pausa la estancia %s para que el robot la acepte", room)
        async with self._watch_status(
                robot_id, lambda st: st.work_mode in const.WORK_MODES_CLEANING and not st.charging) as left:
            await self.clean_rooms(robot_id, [room])
            try:
                await asyncio.wait_for(asyncio.shield(left), ZONE_UNDOCK_TIMEOUT)
            except asyncio.TimeoutError:
                _LOGGER.debug("El robot no avisó de que ha salido de la base; se pausa igualmente")
        async with self._watch_status(
                robot_id, lambda st: st.work_mode in const.WORK_MODES_PAUSED and not st.charging) as paused:
            await self.pause(robot_id)
            try:
                await asyncio.wait_for(asyncio.shield(paused), ZONE_PAUSE_TIMEOUT)
            except asyncio.TimeoutError:
                _LOGGER.debug("El robot no avisó de la pausa; se manda la zona igualmente")

    @contextlib.asynccontextmanager
    async def _watch_status(self, robot_id: int,
                            match: Callable[[RobotStatus], bool]) -> AsyncIterator[asyncio.Future[None]]:
        """Futuro que se completa con el primer aviso de estado que cumpla ``match``."""
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        def _listener(event: str, rid: int | None, data: Any) -> None:
            if event == EVENT_STATUS and rid == robot_id and match(data) and not fut.done():
                fut.set_result(None)

        remove = self.add_listener(_listener)
        try:
            yield fut
        finally:
            remove()
            if not fut.done():
                fut.cancel()

    @user_action
    async def robot_command(self, robot_id: int, control: str, data: dict[str, Any] | None = None, *,
                            wait: bool = True) -> dict[str, Any] | None:
        """Manda un comando tal cual al robot (para depurar) y registra la respuesta en el log."""
        data = dict(data or {})
        wait = bool(data.pop("wait", wait))
        reply = await self.send_to_robot(robot_id, control, data, wait=wait)
        _LOGGER.info("Comando %s %s → %s", control, _dumps(data), _dumps(reply) if reply is not None else "(sin esperar)")
        return reply

    @user_action
    async def clear_zones(self, robot_id: int) -> RobotMap:
        """Borra las zonas de limpieza guardadas en el mapa (``set_area`` vacío). Devuelve el mapa releído."""
        robot_map = self.maps.get(robot_id) or await self.get_map(robot_id)
        await self.send_to_robot(robot_id, "set_area", {
            "map_head_id": _map_head_id(robot_map), "clean_plan_id": 0, "VirwallCount": 0, "virwallList": [],
        })
        await asyncio.sleep(ROOM_EDIT_MAP_DELAY)
        return await self.get_map(robot_id, force=True)

    @user_action
    async def clean_rooms(self, robot_id: int, room_ids: Iterable[int] | None = None, *,
                          wind_power: int | None = None, water_level: int | None = None,
                          twice_clean: bool | None = None) -> None:
        """Limpia las estancias indicadas (todas si ``room_ids`` es None) con ``setRoomCleanPlan``.

        Es lo que hace la app con "limpieza única" (con todas las estancias). Mandar solo
        algunas no se ha podido verificar con la app: ver API.md §5.4.
        """
        rooms = await self.get_rooms(robot_id)
        by_id = {r.room_id: r for r in rooms}
        if room_ids is None:
            selected = rooms
        else:
            ids = [int(i) for i in room_ids]
            unknown = [i for i in ids if i not in by_id]
            if unknown:
                valid = ", ".join(f"{r.room_id} ({r.name})" for r in rooms)
                raise CongaError(f"estancias desconocidas: {unknown}. Válidas: {valid}")
            selected = [by_id[i] for i in dict.fromkeys(ids)]
        if not selected:
            raise CongaError("no hay estancias que limpiar")
        try:
            prefs = await self.get_room_preferences(robot_id)
        except CongaError as err:
            _LOGGER.debug("Sin preferencias por estancia (%s); se usan las de por defecto", err)
            prefs = {}
        order = build_room_clean_order(selected, prefs, wind_power=wind_power,
                                       water_level=water_level, twice_clean=twice_clean)
        await self.send_to_robot(robot_id, "setRoomCleanPlan", {"order": order})

    @user_action
    async def clean_all(self, robot_id: int) -> None:
        """Limpieza única de toda la casa, como el botón de la app."""
        await self.clean_rooms(robot_id, None)

    @user_action
    async def set_mode(self, robot_id: int, mode_type: int, value: int) -> dict[str, Any] | None:
        data = dict(const.DEVICE_CTRL_BASE)
        data.update(type=mode_type, value=value)
        return await self.send_to_robot(robot_id, "set_mode", data)

    @user_action
    async def set_time(self, robot_id: int, *, now: float | None = None,
                       utc_offset: int | None = None) -> None:
        """Pone en hora el robot (``set_time``, API.md §5.1), como hace la app al conectarse.

        ``utc_offset`` es la diferencia con UTC en segundos (3600 en invierno en España, 7200 en
        verano); por defecto, la del sistema. El robot no cambia solo de hora en verano/invierno.
        """
        if now is None:
            now = time.time()
        if utc_offset is None:
            utc_offset = time.localtime(now).tm_gmtoff
        await self.send_to_robot(robot_id, "set_time", {"timezone": int(utc_offset), "time": int(now)})

    @user_action
    async def set_preference(self, robot_id: int, *, wind_power: int | None = None,
                             water_level: int | None = None) -> None:
        """Potencia y agua por defecto (``set_preference``, API.md §5.6), como el diálogo de la app."""
        if wind_power is None and water_level is None:
            raise CongaError("indica la potencia o el agua")
        if wind_power is not None and wind_power not in const.WIND_POWER_LEVELS:
            raise CongaError(f"potencia no válida: {wind_power}")
        if water_level is not None and water_level not in const.WATER_LEVEL_VALUES:
            raise CongaError(f"nivel de agua no válido: {water_level}")
        for pref_type, value in ((const.PREF_TYPE_WIND, wind_power), (const.PREF_TYPE_WATER, water_level)):
            if value is not None:
                data = dict(const.DEVICE_CTRL_BASE)
                data.update(type=pref_type, value=value)
                # El robot no contesta con un push «set_preference»: se comprueba en el estado.
                await self.send_to_robot(robot_id, "set_preference", data, wait=False)
        await asyncio.sleep(PREFERENCE_SETTLE)
        status = await self.get_status(robot_id, force=True)
        if (wind_power is not None and status.wind_power != wind_power) or (
                water_level is not None and status.water_level != water_level):
            raise CongaError(f"el robot no aplicó el cambio (potencia {status.wind_power}, "
                             f"agua {status.water_level})")

    @user_action
    async def pause(self, robot_id: int) -> None:
        await self.set_mode(robot_id, const.MODE_TYPE_CLEAN, const.MODE_VALUE_PAUSE)

    @user_action
    async def resume(self, robot_id: int) -> None:
        await self.set_mode(robot_id, const.MODE_TYPE_CLEAN, const.MODE_VALUE_START)

    @user_action
    async def stop(self, robot_id: int) -> None:
        """Sin verificar en captura (API.md §5.2)."""
        await self.set_mode(robot_id, const.MODE_TYPE_CLEAN, const.MODE_VALUE_STOP)

    @user_action
    async def return_to_base(self, robot_id: int) -> None:
        await self.set_mode(robot_id, const.MODE_TYPE_DOCK, const.MODE_VALUE_START)


def build_room_clean_order(rooms: Iterable[Room], prefs: dict[int, dict[str, Any]] | None = None, *,
                           wind_power: int | None = None, water_level: int | None = None,
                           twice_clean: bool | None = None) -> dict[str, Any]:
    """Orden ``setRoomCleanPlan`` idéntica a la de la app (API.md §5.3)."""
    prefs = prefs or {}
    room_per = []
    for r in rooms:
        p = prefs.get(r.room_id, {})
        room_per.append({
            "carpet": p.get("carpet", 0),
            "cleanmode": p.get("cleanmode", 0),
            "isDone": False,
            "isExist": False,
            "isExpland": False,
            "room_id": r.room_id,
            "room_material": 0,
            "room_name": r.name,
            "room_type": p.get("room_type", 0),
            "sweep_mode": 0,
            "twiceclean": int(twice_clean) if twice_clean is not None
            else p.get("twiceclean", const.DEFAULT_TWICE_CLEAN),
            "waterlevel": water_level if water_level is not None
            else p.get("waterlevel", const.DEFAULT_WATER_LEVEL),
            "windpower": wind_power if wind_power is not None
            else p.get("windpower", const.DEFAULT_WIND_POWER),
        })
    return {"arealist": [], "day_time": 0, "enable": 0, "mapid": 0, "orderid": 0, "repeat": 0,
            "roomPer": room_per, "virwallList": [], "weekday": 0}


def build_zone_area(area_id: int, zone: tuple[float, float, float, float], *,
                    twice_clean: bool = False) -> dict[str, Any]:
    """Zona de ``set_area`` como la arma la app (``WallAndAreaListBean``): esquinas en metros, en texto."""
    x1, y1, x2, y2 = zone
    # Mismo orden que la app: arriba-izquierda, abajo-izquierda, abajo-derecha, arriba-derecha.
    corners = [(x1, y2), (x1, y1), (x2, y1), (x2, y2)]
    return {"Count": len(corners), "ID": area_id,
            "PointList": [{"PointX": str(round(x, 3)), "PointY": str(round(y, 3))} for x, y in corners],
            "Type": const.AREA_TYPE_CLEAN_TWICE if twice_clean else const.AREA_TYPE_CLEAN}


def zone_id() -> int:
    """Id de zona como ``MapUtils.getRandomId`` de la app: aleatorio de 8 bits << 16 | hora en ms (16 bits)."""
    raw = (random.randrange(256) << 16) | (int(time.time() * 1000) & 0xFFFF)
    return raw or 1


def _map_head_id(robot_map: RobotMap) -> int:
    return int(robot_map.head.get("mapHeadId") or robot_map.map_id or 0)


def plan_order_template() -> dict[str, Any]:
    """Campos de ``SubscribeTask6090.CleanOrder`` de la app, con sus valores por defecto."""
    return {"arealist": [], "day_time": 0, "enable": 1, "mapid": 0, "order_name": "", "orderid": 0,
            "repeat": 1, "roomPer": [], "virwallList": [], "weekday": 0}


def apply_room_settings(prefs: dict[int, dict[str, Any]], settings: dict[int, dict[str, Any]] | None,
                        room_ids: Iterable[int] = (), *,
                        wind_power: int | None = None, water_level: int | None = None,
                        twice_clean: bool | None = None) -> dict[int, dict[str, Any]]:
    """Preferencias por estancia con los cambios pedidos: generales y luego los de cada estancia."""
    general = {"windpower": wind_power, "waterlevel": water_level,
               "twiceclean": int(twice_clean) if twice_clean is not None else None}
    out = {rid: dict(p) for rid, p in prefs.items()}
    ids = set(out) | set(settings or {}) | set(room_ids)
    for rid in ids:
        p = out.setdefault(rid, {})
        p.update({k: v for k, v in general.items() if v is not None})
        s = (settings or {}).get(rid) or {}
        for src, dst in (("wind_power", "windpower"), ("water_level", "waterlevel"), ("twice_clean", "twiceclean"),
                         ("clean_mode", "cleanmode"), ("carpet_boost", "carpet")):
            if s.get(src) is not None:
                p[dst] = int(s[src])
    return out


def build_plan_order(rooms: Iterable[Room], prefs: dict[int, dict[str, Any]] | None = None, *,
                     name: str, minute_of_day: int, weekday: int, map_id: int, plan_id: int,
                     enabled: bool = True, repeat: bool = True, wind_power: int | None = None,
                     water_level: int | None = None, twice_clean: bool | None = None) -> dict[str, Any]:
    """Orden ``setOrder6090`` como la construye la app (``savePlanTime6090``)."""
    room_per = build_room_clean_order(rooms, prefs, wind_power=wind_power, water_level=water_level,
                                      twice_clean=twice_clean)["roomPer"]
    for r in room_per:
        # PlanRoomListAdapter: sin agua (0 o 10) = solo aspirar (1); con agua = aspirar y fregar (3).
        r["sweep_mode"] = 1 if r["waterlevel"] in (0, 10) else 3
    return {**plan_order_template(), "day_time": minute_of_day, "enable": int(bool(enabled)),
            "mapid": map_id, "order_name": name or "Plan", "orderid": plan_id,
            "repeat": int(bool(repeat)), "roomPer": room_per, "weekday": weekday}


def build_map_plan(robot_map: RobotMap, names: dict[int, str]) -> dict[str, Any]:
    """Datos de ``setPlanData6090`` (``userSelectMapPlan6090`` de la app) con nombres cambiados."""
    data = robot_map.data
    if data.get("virtualWalls") or (data.get("areasInfo") and not _clean_zones_only(robot_map)):
        raise CongaError("el mapa tiene paredes virtuales o zonas prohibidas: cambia el nombre desde "
                         "la app de Cecotec (reenviarlas desde aquí no está verificado)")
    rooms = [r for r in data.get("roomDataInfo") or [] if "roomId" in r]
    known = {int(r["roomId"]) for r in rooms}
    unknown = [i for i in names if i not in known]
    if unknown:
        raise CongaError(f"estancias desconocidas: {unknown}")
    map_id = int(robot_map.head.get("mapHeadId") or robot_map.map_id or 0)
    map_name = ""
    for house in data.get("houseInfos") or []:
        for m in house.get("maps") or []:
            if int(m.get("mapHeadId") or 0) == map_id:
                map_name = m.get("mapName") or ""
    room_info = [{
        "cleanStatus": int(r.get("cleanState") or 0),
        "roomID": int(r["roomId"]),
        "roomMaterialId": int(r.get("meterialId") or 0),
        "roomName": names.get(int(r["roomId"]), r.get("roomName") or ""),
        "roomTypeId": int(r.get("roomTypeId") or 0),
    } for r in rooms]
    return {"mapName": map_name, "mapid": map_id, "roomInfo": room_info, "virwallList": []}


def _clean_zones_only(robot_map: RobotMap) -> bool:
    """True si el mapa solo tiene zonas de limpieza (tipo 200/201), sin paredes ni zonas prohibidas."""
    areas = robot_map.data.get("areasInfo") or []
    clean_types = {const.AREA_TYPE_CLEAN, const.AREA_TYPE_CLEAN_TWICE}
    return bool(areas) and not robot_map.data.get("virtualWalls") and all(
        a.get("type") in clean_types for a in areas)


def _parse_id_list(value: Any) -> list[int]:
    """``BIND_LIST`` llega como texto JSON (``'["123"]'``); acepta también lista o "1,2"."""
    value = _maybe_json(value)
    if isinstance(value, (str, int)):
        value = str(value).split(",")
    out: list[int] = []
    for x in value or []:
        s = str(x).strip().strip('"')
        if s.isdigit():
            out.append(int(s))
    return out


def _prefs_from_orders(orders: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    prefs: dict[int, dict[str, Any]] = {}
    for order in orders:
        for r in order.get("roomPer") or []:
            try:
                rid = int(r.get("room_id"))
            except (TypeError, ValueError):
                continue
            prefs.setdefault(rid, r)
    return prefs
