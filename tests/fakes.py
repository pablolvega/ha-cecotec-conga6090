"""Utilidades de prueba: codificador protobuf mínimo y servidor WebSocket simulado.

No usan datos reales: mapa sintético, ids y credenciales de prueba.
"""
from __future__ import annotations

import asyncio
import json
import struct
import zlib
from typing import Any

from aiohttp import WSMsgType, web

ROBOT_ID = 4242
USER_ID = 777
USERNAME = "prueba@example.invalid"
PASSWORD = "clave-de-prueba"
TOKEN = "token-de-prueba"


# ---------------------------------------------------------------- protobuf

def _varint(v: int) -> bytes:
    v &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def f_int(num: int, v: int) -> bytes:
    return _varint(num << 3) + _varint(v)


def f_float(num: int, v: float) -> bytes:
    return _varint(num << 3 | 5) + struct.pack("<f", v)


def f_bytes(num: int, b: bytes) -> bytes:
    return _varint(num << 3 | 2) + _varint(len(b)) + b


def rect_chain(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
    """Celdas del borde de un rectángulo (incluido), en orden, como ``roomChain``."""
    pts = [(x, y0) for x in range(x0, x1 + 1)] + [(x1, y) for y in range(y0 + 1, y1 + 1)]
    pts += [(x, y1) for x in range(x1 - 1, x0 - 1, -1)] + [(x0, y) for y in range(y1 - 1, y0, -1)]
    return pts


def _chain(room_id: int, pts: list[tuple[int, int]]) -> bytes:
    return f_int(1, room_id) + b"".join(f_bytes(2, f_int(1, x) + f_int(2, y) + f_int(3, -1)) for x, y in pts)


def make_robot_map(size: int = 40, map_id: int = 99, live: bool = True,
                   marks: dict[tuple[int, int], int] | None = None,
                   names: dict[int, str] | None = None, walls: bool = False,
                   layout: str = "normal") -> bytes:
    """Mapa 40x40: pared alrededor, estancia 10 a la izquierda, 11 a la derecha (limpiada).

    ``marks`` cambia celdas concretas (x, y) de la rejilla, para comprobar dónde caen al dibujar.
    ``layout``: ``"split"`` parte la 10 en 10 (arriba) y 12 (abajo, y < 20); ``"merged"`` une la 11
    a la 10.
    """
    grid = bytearray(size * size)
    for y in range(5, 35):
        for x in range(5, 35):
            edge = x in (5, 34) or y in (5, 34)
            room = 10 if x < 20 else 61
            if layout == "split" and x < 20 and y < 20:
                room = 12
            elif layout == "merged":
                room = 10
            grid[y * size + x] = 255 if edge else room
    for (x, y), value in (marks or {}).items():
        grid[y * size + x] = value
    head = (f_int(1, map_id) + f_int(2, size) + f_int(3, size) + f_float(4, -1.0) + f_float(5, -1.0)
            + f_float(6, 1.0) + f_float(7, 1.0) + f_float(8, 0.05))
    names = {10: "Salón", 11: "Cocina", 12: "Estancia 12", **(names or {})}
    room10 = f_int(1, 10) + f_bytes(2, names[10].encode()) + f_bytes(8, f_float(1, -0.4) + f_float(2, 0.0))
    room11 = f_int(1, 11) + f_bytes(2, names[11].encode()) + f_bytes(8, f_float(1, 0.4) + f_float(2, 0.0))
    room12 = f_int(1, 12) + f_bytes(2, names[12].encode()) + f_bytes(8, f_float(1, -0.4) + f_float(2, -0.4))
    rooms = {"normal": [room10, room11], "split": [room10, room11, room12], "merged": [room10]}[layout]
    house = f_int(1, 7) + f_bytes(2, b"Casa") + f_bytes(5, f_int(1, map_id) + f_bytes(2, b"Casa"))
    wall = f_bytes(9, f_int(2, 1) + f_bytes(4, f_float(1, 0.0) + f_float(2, 0.0))) if walls else b""
    charger = f_float(1, 0.0) + f_float(2, -0.6) + f_float(3, 0.0)
    pose = f_int(1, 1) + f_int(2, 1) + f_float(3, 0.2) + f_float(4, 0.2) + f_float(5, 1.0)
    path = f_int(1, 1) + b"".join(
        f_bytes(2, f_int(1, 1) + f_float(2, x / 10) + f_float(3, -0.5 + x / 20)) for x in range(-5, 6))
    return (f_int(1, 0 if live else 3) + f_bytes(3, head) + f_bytes(4, f_bytes(1, bytes(grid)))
            + f_bytes(6, path) + f_bytes(7, charger) + f_bytes(8, pose)
            + b"".join(f_bytes(12, r) for r in rooms)
            + f_bytes(14, _chain(10, rect_chain(6, 6, 19, 33))) + f_bytes(14, _chain(11, rect_chain(20, 6, 33, 33)))
            + f_bytes(17, house) + wall)


def history_file() -> bytes:
    """Archivo de una limpieza del historial tal como lo sirve ``nas/downLoad``."""
    return zlib.compress(make_robot_map(live=False))


def frame(ftype: int, payload: bytes, robot_id: int = ROBOT_ID, seq: int = 1) -> bytes:
    topic = b"sweeper-map/syn"
    return (bytes([1]) + struct.pack(">H", len(topic)) + topic + bytes([ftype])
            + seq.to_bytes(3, "big") + struct.pack(">II", robot_id, len(payload)) + payload)


def live_map_frame(**kw: Any) -> bytes:
    return frame(1, zlib.compress(make_robot_map(**kw)))


def saved_maps_frame(map_id: int = 99) -> bytes:
    body = zlib.compress(make_robot_map(map_id=map_id, live=False))
    return frame(3, struct.pack("<I", 1) + struct.pack("<II", map_id, len(body)) + body)


def pose_frame(x: float, y: float, phi: float) -> bytes:
    return frame(0, struct.pack("<II", 0, 5) + b"\x00" + struct.pack("<fff", x, y, phi))


STATUS = {
    "dustBox_type": 1, "workMode": 0, "cleaning_roomId": 0, "repeatClean": 0, "battary": 200,
    "mop_type": 0, "areaCleanFlag": 1, "current_map_name": "Casa", "control": "status",
    "map_head_id": 99, "chargeStatus": 1, "type": 3, "cleanSize": 0, "cleanTime": 0,
    "faultCode": 2105, "waterlevel": 10, "house_name": "Casa", "map_count": 1, "did": ROBOT_ID,
}


# ---------------------------------------------------------------- servidor simulado

HISTORY_IMAGE = f"oss-sweeper-report/history/17122026/{ROBOT_ID}/{ROBOT_ID}_1700000000_1700003000.png"


class FakeCloud:
    """Imita el WebSocket de 3irobotix con el comportamiento visto en las capturas."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.commands: list[dict[str, Any]] = []
        self.logins = {"password": 0, "token": 0}
        self.valid_tokens = {TOKEN}
        self.connections = 0
        self.work_mode = 0  # como el robot: 1 limpiando, 4 en pausa, 30 limpiando una zona
        self.docked = True
        self.send_empty_map = False
        self.room_names: dict[int, str] = {}
        self.map_walls = False
        self.map_layout = "normal"
        self.orders: list[dict[str, Any]] = [
            {"orderid": 5001, "order_name": "Mañanas", "enable": 1, "repeat": 1, "weekday": 0b0101010,
             "day_time": 9 * 60 + 15, "mapid": 99, "arealist": [], "virwallList": [], "roomPer": [
                 {"room_id": 10, "room_name": "Salón", "windpower": 1, "waterlevel": 20, "twiceclean": 1,
                  "carpet": 0, "cleanmode": 0, "room_type": 0}]},
            {"orderid": 5002, "order_name": "Apagado", "enable": 0, "repeat": 1, "weekday": 0b1111111,
             "day_time": 20 * 60, "mapid": 99, "arealist": [], "virwallList": [], "roomPer": []}]
        self.sockets: list[web.WebSocketResponse] = []
        self.kicked: set[web.WebSocketResponse] = set()
        self.app = web.Application()
        self.app.router.add_get("/", self.handler)
        self.app.router.add_get("/nas/downLoad", self.history_image)
        self.image_requests: list[str] = []
        self.runner: web.AppRunner | None = None
        self.url = ""

    async def start(self) -> None:
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        self.url = f"ws://127.0.0.1:{port}/"

    @property
    def image_url(self) -> str:
        """Sustituto de ``const.DEFAULT_HISTORY_IMAGE_URL`` (imágenes del historial)."""
        return self.url.replace("ws://", "http://") + "nas/downLoad"

    async def history_image(self, request: web.Request) -> web.Response:
        """Como la nube: el «.png» es el mapa de la limpieza (protobuf, mapType 3) comprimido."""
        self.image_requests.append(request.query.get("name", ""))
        return web.Response(body=history_file(), content_type="application/octet-stream",
                            headers={"Content-Disposition": "attachment;filename=x.png"})

    async def stop(self) -> None:
        for ws in self.sockets:
            await ws.close()
        if self.runner:
            await self.runner.cleanup()

    async def kick_out(self, code: int = 5, close_after: float = 0.0) -> None:
        """Expulsión. 5 = otra sesión con la misma cuenta; 1 = no llegó el latido.

        ``close_after``: segundos que el servidor tarda en cerrar el socket tras el aviso.
        """
        ws = self.sockets[-1]
        self.kicked.add(ws)  # como el servidor real: tras el aviso ya no atiende a esa sesión
        await ws.send_str(json.dumps({"tag": "kick_out", "content": str(code)}))
        if close_after:
            await asyncio.sleep(close_after)
        await ws.close(code=1006)

    async def push_status(self, **changes: Any) -> None:
        await self.sockets[-1].send_str(json.dumps(
            {"tag": "sweeper-transmit/to_bind", "content": {**STATUS, **changes}}))

    async def handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        self.sockets.append(ws)
        authed = False
        async for msg in ws:
            if msg.type != WSMsgType.TEXT or ws in self.kicked:
                continue
            o = json.loads(msg.data)
            self.requests.append(o)
            content = json.loads(o["content"]) if o["content"] else None
            svc = o["service"].split("?")[0]

            async def reply(result: Any, code: int = 0) -> None:
                await ws.send_str(json.dumps({"code": code, "traceId": o["traceId"],
                                              "service": svc, "result": result}))

            if svc == "sweeper-app-user/auth/login":
                if content["username"] == USERNAME and content["password"] == PASSWORD:
                    self.logins["password"] += 1
                    authed = True
                    await reply({"data": {"AUTH": TOKEN, "BIND_LIST": json.dumps([str(ROBOT_ID)])},
                                 "clientType": "PHONE", "id": str(USER_ID)})
                else:
                    await reply(None, code=1)
            elif svc == "sweeper-app-user/auth/login_token":
                if content["token"] in self.valid_tokens and content["userId"] == USER_ID:
                    self.logins["token"] += 1
                    authed = True
                    await reply({"data": {"BIND_LIST": json.dumps([str(ROBOT_ID)])}, "clientType": "PHONE",
                                 "id": str(USER_ID)})
                else:
                    await reply(None, code=2)
            elif not authed:
                await reply(None, code=401)
            elif svc == "sweeper-robot-center/app/get_user_bind":
                # Como el servidor real: versions y stats son texto con JSON dentro
                await reply([{"robotId": str(ROBOT_ID), "nickname": "Conga", "modeType": "CRL30S",
                              "versions": json.dumps([{"packageType": "target", "version": 32,
                                                       "versionName": "S3.5.32", "ctrlVersion": "V5.0"}]),
                              "status": 1,
                              "stats": json.dumps({"clientType": "PHONE", "data": STATUS})}])
            elif svc == "sweeper-report/app/sweeping_info":
                await reply({"total": "1", "data": [{"beginTime": 1_700_000_000, "endTime": 1_700_003_000,
                                                     "cleanTime": 50, "totalArea": 2880, "taskStatus": 1,
                                                     "cleanPerfer": 3, "waterCtrl": 12, "cleanType": 52,
                                                     "sweepOrMopping": 0, "mapName": "Casa", "roomName": "",
                                                     "id": "77",
                                                     "sweepImgUrl": f"/sweeper-report/robot/nas/downLoad?name={HISTORY_IMAGE}"}]})
            elif svc == "sweeper-transmit/transmit/to_bind":
                await reply(True)
                await self._robot(ws, content["data"], content["targets"][0])
        return ws

    async def _robot(self, ws: web.WebSocketResponse, data: dict[str, Any], robot_id: int) -> None:
        self.commands.append(data)
        control = data["control"]
        await asyncio.sleep(0.01)

        async def push(content: dict[str, Any]) -> None:
            await ws.send_str(json.dumps({"tag": "sweeper-transmit/to_bind",
                                          "content": {**content, "did": robot_id}}))

        async def set_work_mode(mode: int, charging: bool = False) -> None:
            self.work_mode = mode
            await push({**STATUS, "control": "status", "workMode": mode, "chargeStatus": int(charging)})

        if control == "get_status":
            await push({**STATUS, "control": "get_status", "workMode": self.work_mode})
        elif control == "get_map":
            await push({"result": 0, "control": "get_map", "type": 0})
            if self.send_empty_map:
                await ws.send_bytes(frame(1, zlib.compress(b"")))
            else:
                await ws.send_bytes(pose_frame(0.1, 0.2, 0.3))
                await ws.send_bytes(live_map_frame(names=self.room_names, walls=self.map_walls,
                                                   layout=self.map_layout))
        elif control == "set_area" and data.get("VirwallCount"):
            await push({"result": 0, "control": control})
        elif control == "getMapAll":
            await push({"result": 0, "control": "getMapAll"})
            await ws.send_bytes(saved_maps_frame())
        elif control == "getOrder6090":
            await push({"control": "getOrder6090", "orders": self.orders})
        elif control == "setOrder6090":
            order = data["order"]
            self.orders = [o for o in self.orders if o["orderid"] != order["orderid"]] + [order]
            await push({"result": 0, "control": control})
        elif control == "deleteOrder6090":
            self.orders = [o for o in self.orders if o["orderid"] != data["orderid"]]
            await push({"result": 0, "control": control})
        elif control == "setPlanData6090":
            self.room_names.update({r["roomID"]: r["roomName"] for r in data["roomInfo"]})
            await push({"result": 0, "control": control})
        elif control == "splitRoom":
            self.map_layout = "split"
            await push({"result": 0, "control": control})
        elif control == "mergeRooms":
            self.map_layout = "merged"
            await push({"result": 0, "control": control})
        elif control == "set_mode":
            await push({"result": 0, "control": "set_mode", "value": data["value"], "ctrltype": data["type"]})
            # Como el robot real: la zona solo arranca desde una limpieza en pausa o en modo zona.
            if (data["type"], data["value"]) == (6, 1):
                await set_work_mode(30 if self.work_mode in (4, 30, 31, 35) else 0)
            elif (data["type"], data["value"]) == (0, 2) and self.work_mode == 1:
                # En pausa sobre la base vuelve a 0 enseguida; fuera, se queda en 4.
                await set_work_mode(0 if self.docked else 4, self.docked)
        elif control == "setRoomCleanPlan":
            await push({"result": 0, "control": control})
            await set_work_mode(1, self.docked)
            await asyncio.sleep(0.05)
            self.docked = False  # sale de la base
            await set_work_mode(1)
        else:
            await push({"result": 0, "control": control})
