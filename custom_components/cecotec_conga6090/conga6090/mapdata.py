"""Mapa de la Conga 6090: tramas binarias, protobuf ``RobotMap`` y dibujo en PNG.

Formato de cada mensaje binario del WebSocket (big-endian), ver API.md §6:

    u8   version        (1)
    u16  topic_len      (15)
    str  topic          ("sweeper-map/syn")
    u8   frame_type     (0 = posición, 1 = mapa en vivo, 3 = mapas guardados)
    u24  seq            (contador)
    u32  robot_id
    u32  payload_len
    payload:
      tipo 0: u32le 0, u32le pose_id, u8 0, f32le x, f32le y, f32le phi
      tipo 1: zlib(RobotMap)
      tipo 3: u32le count, y por cada mapa: u32le map_id, u32le len, zlib(RobotMap)

El esquema protobuf se reconstruyó de las clases proto-lite de la app
(``com.irobotix.robot.proto.MapData``). No depende de la librería ``protobuf``.
"""
from __future__ import annotations

import io
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

FRAME_POSE = 0
FRAME_LIVE_MAP = 1
FRAME_SAVED_MAPS = 3

# Valores de la rejilla
CELL_UNKNOWN = 0
CELL_FLOOR = 1
CELL_WALL = 255
ROOM_MIN, ROOM_MAX = 10, 49
CLEANED_OFFSET = 50  # 60–99 = estancia (valor-50) ya limpiada

# ---------------------------------------------------------------- protobuf mínimo

# número de campo -> (nombre, tipo, repetido). Tipos: int, float, str, bytes o nombre de mensaje.
SCHEMA: dict[str, dict[int, tuple[str, str, bool]]] = {
    "RobotMap": {
        1: ("mapType", "int", False),
        2: ("mapExtInfo", "MapExtInfo", False),
        3: ("mapHead", "MapHeadInfo", False),
        4: ("mapData", "MapDataInfo", False),
        5: ("mapInfo", "AllMapInfo", True),
        6: ("historyPose", "DeviceHistoryPoseInfo", False),
        7: ("chargeStation", "DevicePoseDataInfo", False),
        8: ("currentPose", "DeviceCurrentPoseInfo", False),
        9: ("virtualWalls", "DeviceAreaDataInfo", True),
        10: ("areasInfo", "DeviceAreaDataInfo", True),
        11: ("navigationPoints", "DeviceNavigationPointDataInfo", True),
        12: ("roomDataInfo", "RoomDataInfo", True),
        13: ("roomMatrix", "DeviceRoomMatrix", False),
        14: ("roomChain", "DeviceRoomChainDataInfo", True),
        15: ("objects", "ObjectDataInfo", True),
        16: ("furnitureInfo", "FurnitureDataInfo", True),
        17: ("houseInfos", "HouseInfo", True),
    },
    "MapExtInfo": {1: ("taskBeginDate", "int", False), 2: ("mapUploadDate", "int", False),
                   3: ("mapValid", "int", False), 4: ("angle", "float", False)},
    "MapHeadInfo": {1: ("mapHeadId", "int", False), 2: ("sizeX", "int", False), 3: ("sizeY", "int", False),
                    4: ("minX", "float", False), 5: ("minY", "float", False), 6: ("maxX", "float", False),
                    7: ("maxY", "float", False), 8: ("resolution", "float", False)},
    "MapDataInfo": {1: ("mapData", "bytes", False)},
    "AllMapInfo": {1: ("mapHeadId", "int", False), 2: ("mapName", "str", False)},
    "DeviceHistoryPoseInfo": {1: ("poseId", "int", False), 2: ("points", "DeviceCoverPointDataInfo", True)},
    "DeviceCoverPointDataInfo": {1: ("update", "int", False), 2: ("x", "float", False), 3: ("y", "float", False)},
    "DevicePoseDataInfo": {1: ("x", "float", False), 2: ("y", "float", False), 3: ("phi", "float", False)},
    "DeviceCurrentPoseInfo": {1: ("poseId", "int", False), 2: ("update", "int", False), 3: ("x", "float", False),
                              4: ("y", "float", False), 5: ("phi", "float", False)},
    "DeviceAreaDataInfo": {1: ("status", "int", False), 2: ("type", "int", False), 3: ("areaIndex", "int", False),
                           4: ("points", "DevicePointInfo", True)},
    "DevicePointInfo": {1: ("x", "float", False), 2: ("y", "float", False)},
    "DeviceNavigationPointDataInfo": {1: ("pointId", "int", False), 2: ("status", "int", False),
                                      3: ("pointType", "int", False), 4: ("x", "float", False),
                                      5: ("y", "float", False), 6: ("phi", "float", False)},
    "RoomDataInfo": {1: ("roomId", "int", False), 2: ("roomName", "str", False), 3: ("roomTypeId", "int", False),
                     4: ("meterialId", "int", False), 5: ("cleanState", "int", False), 6: ("roomClean", "int", False),
                     7: ("roomCleanIndex", "int", False), 8: ("roomNamePost", "DevicePointInfo", False),
                     9: ("cleanPerfer", "CleanPerferenceDataInfo", False)},
    "CleanPerferenceDataInfo": {1: ("cleanMode", "int", False), 2: ("waterLevel", "int", False),
                                3: ("windPower", "int", False), 4: ("twiceClean", "int", False)},
    "DeviceRoomMatrix": {1: ("matrix", "bytes", False)},
    "DeviceRoomChainDataInfo": {1: ("roomId", "int", False), 2: ("points", "DeviceChainPointDataInfo", True)},
    "DeviceChainPointDataInfo": {1: ("x", "int", False), 2: ("y", "int", False), 3: ("value", "int", False)},
    "ObjectDataInfo": {1: ("objectId", "int", False), 2: ("objectTypeId", "int", False),
                       3: ("objectName", "str", False), 4: ("confirm", "int", False), 5: ("x", "float", False),
                       6: ("y", "float", False), 7: ("url", "str", False)},
    "FurnitureDataInfo": {1: ("id", "int", False), 2: ("typeId", "int", False),
                          3: ("points", "DevicePointInfo", True), 4: ("url", "str", False)},
    "HouseInfo": {1: ("id", "int", False), 2: ("name", "str", False), 3: ("curMapCount", "int", False),
                  4: ("maxMapSize", "int", False), 5: ("maps", "AllMapInfo", True)},
}


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _to_int32(v: int) -> int:
    v &= (1 << 64) - 1
    return v - (1 << 64) if v >= 1 << 63 else v


def decode_message(buf: bytes, msg: str) -> dict[str, Any]:
    """Decodifica un mensaje protobuf según ``SCHEMA`` (campos desconocidos se ignoran)."""
    schema = SCHEMA[msg]
    out: dict[str, Any] = {}
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            raw, i = _varint(buf, i)
        elif wt == 1:
            raw, i = buf[i:i + 8], i + 8
        elif wt == 2:
            ln, i = _varint(buf, i)
            raw, i = buf[i:i + ln], i + ln
        elif wt == 5:
            raw, i = buf[i:i + 4], i + 4
        else:
            raise ValueError(f"wire type {wt} no soportado en {msg}")
        if num not in schema:
            continue
        name, typ, repeated = schema[num]
        if typ == "int":
            val: Any = _to_int32(raw)
        elif typ == "float":
            val = struct.unpack("<f", raw)[0] if wt == 5 else struct.unpack("<d", raw)[0]
        elif typ == "str":
            val = bytes(raw).decode("utf-8", "replace")
        elif typ == "bytes":
            val = bytes(raw)
        else:
            val = decode_message(raw, typ)
        if repeated:
            out.setdefault(name, []).append(val)
        else:
            out[name] = val
    return out


# ---------------------------------------------------------------- modelos

@dataclass(frozen=True)
class Room:
    room_id: int
    name: str
    label_x: float | None = None
    label_y: float | None = None


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    phi: float = 0.0


@dataclass
class RobotMap:
    """Un mapa decodificado. ``raw`` es el protobuf sin comprimir (para guardarlo en caché)."""

    data: dict[str, Any]
    raw: bytes = field(repr=False, default=b"")
    map_id: int | None = None

    @classmethod
    def from_protobuf(cls, raw: bytes, map_id: int | None = None) -> RobotMap:
        data = decode_message(raw, "RobotMap")
        head_id = data.get("mapHead", {}).get("mapHeadId")
        return cls(data=data, raw=raw, map_id=map_id if map_id is not None else head_id)

    # -- datos básicos
    @property
    def head(self) -> dict[str, Any]:
        return self.data.get("mapHead", {})

    @property
    def width(self) -> int:
        return int(self.head.get("sizeX", 0))

    @property
    def height(self) -> int:
        return int(self.head.get("sizeY", 0))

    @property
    def grid(self) -> bytes:
        return self.data.get("mapData", {}).get("mapData", b"")

    @property
    def is_live(self) -> bool:
        return self.data.get("mapType", 0) == 0

    @property
    def rooms(self) -> list[Room]:
        out = []
        for r in self.data.get("roomDataInfo", []):
            if "roomId" not in r:
                continue
            post = r.get("roomNamePost") or {}
            out.append(Room(int(r["roomId"]), r.get("roomName", "") or f"Estancia {r['roomId']}",
                            post.get("x"), post.get("y")))
        return out

    @property
    def charger(self) -> Pose | None:
        c = self.data.get("chargeStation")
        return Pose(c.get("x", 0.0), c.get("y", 0.0), c.get("phi", 0.0)) if c else None

    @property
    def robot(self) -> Pose | None:
        c = self.data.get("currentPose")
        return Pose(c.get("x", 0.0), c.get("y", 0.0), c.get("phi", 0.0)) if c else None

    @property
    def path(self) -> list[tuple[float, float]]:
        pts = self.data.get("historyPose", {}).get("points", [])
        return [(p.get("x", 0.0), p.get("y", 0.0)) for p in pts]

    def is_valid(self) -> bool:
        """Un mapa es válido si tiene rejilla del tamaño esperado y alguna celda conocida."""
        w, h, g = self.width, self.height, self.grid
        return w > 0 and h > 0 and len(g) == w * h and any(g)

    # -- coordenadas
    def world_to_cell(self, x: float, y: float) -> tuple[float, float]:
        res = self.head.get("resolution", 0.05) or 0.05
        return (x - self.head.get("minX", 0.0)) / res, (y - self.head.get("minY", 0.0)) / res

    def cell_to_world(self, cx: float, cy: float) -> tuple[float, float]:
        res = self.head.get("resolution", 0.05) or 0.05
        return self.head.get("minX", 0.0) + cx * res, self.head.get("minY", 0.0) + cy * res

    # -- dibujo
    def render_png(self, *, scale: int = 4, pose: Pose | None = None, crop: bool = True,
                   margin: int = 8) -> bytes:
        """Dibuja el mapa y devuelve un PNG. Necesita Pillow."""
        return render_png(self, scale=scale, pose=pose, crop=crop, margin=margin)


@dataclass(frozen=True)
class Frame:
    type: int
    seq: int
    robot_id: int
    maps: list[RobotMap] = field(default_factory=list)
    pose: Pose | None = None


def parse_frame(data: bytes) -> Frame:
    """Interpreta un mensaje binario del WebSocket."""
    if len(data) < 3 or data[0] != 1:
        raise ValueError("trama de mapa con versión desconocida")
    tlen = struct.unpack(">H", data[1:3])[0]
    p = 3 + tlen
    if len(data) < p + 12:
        raise ValueError("trama de mapa truncada")
    ftype = data[p]
    seq = int.from_bytes(data[p + 1:p + 4], "big")
    robot_id, plen = struct.unpack(">II", data[p + 4:p + 12])
    payload = data[p + 12:p + 12 + plen]
    if ftype == FRAME_POSE:
        if len(payload) < 21:
            raise ValueError("trama de posición truncada")
        x, y, phi = struct.unpack("<fff", payload[9:21])
        return Frame(ftype, seq, robot_id, pose=Pose(x, y, phi))
    if ftype == FRAME_LIVE_MAP:
        return Frame(ftype, seq, robot_id, maps=[RobotMap.from_protobuf(zlib.decompress(payload))])
    if ftype == FRAME_SAVED_MAPS:
        count = struct.unpack("<I", payload[:4])[0]
        q, maps = 4, []
        for _ in range(count):
            map_id, ln = struct.unpack("<II", payload[q:q + 8])
            maps.append(RobotMap.from_protobuf(zlib.decompress(payload[q + 8:q + 8 + ln]), map_id))
            q += 8 + ln
        return Frame(ftype, seq, robot_id, maps=maps)
    raise ValueError(f"tipo de trama {ftype} desconocido")


# ---------------------------------------------------------------- render

_ROOM_COLORS = [
    (110, 168, 254), (255, 179, 102), (129, 212, 150), (240, 128, 160), (180, 150, 250),
    (102, 210, 220), (250, 210, 100), (200, 160, 120), (150, 200, 90), (230, 140, 230),
]
_BG = (0, 0, 0, 0)
_FLOOR = (190, 196, 204)
_WALL = (60, 64, 72)
_PATH = (255, 255, 255)
_CHARGER = (46, 204, 113)
_ROBOT = (33, 120, 255)


def _palette() -> list[int]:
    pal: list[tuple[int, int, int]] = [(0, 0, 0)] * 256
    pal[CELL_FLOOR] = _FLOOR
    pal[2] = _FLOOR
    pal[CELL_WALL] = _WALL
    for v in range(ROOM_MIN, ROOM_MAX + 1):
        r, g, b = _ROOM_COLORS[(v - ROOM_MIN) % len(_ROOM_COLORS)]
        pal[v] = (r, g, b)
        # limpiada: el mismo color, más claro
        pal[v + CLEANED_OFFSET] = (min(255, r + 50), min(255, g + 50), min(255, b + 50))
    for v in (127, 128):
        pal[v] = _FLOOR
    flat: list[int] = []
    for c in pal:
        flat.extend(c)
    return flat


def _font(size: int):
    from PIL import ImageFont

    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def render_png(m: RobotMap, *, scale: int = 4, pose: Pose | None = None, crop: bool = True,
               margin: int = 8) -> bytes:
    from PIL import Image, ImageDraw

    w, h, grid = m.width, m.height, m.grid
    if not m.is_valid():
        raise ValueError("el mapa no tiene rejilla válida")
    img = Image.frombytes("P", (w, h), grid)
    img.putpalette(_palette())
    mask = Image.frombytes("L", (w, h), bytes(255 if v else 0 for v in grid))
    rgba = img.convert("RGBA")
    rgba.putalpha(mask)
    rgba = rgba.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    mask = mask.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    x0, y0 = 0, 0
    if crop:
        box = mask.getbbox()
        if box:
            x0, y0 = max(0, box[0] - margin), max(0, box[1] - margin)
            x1, y1 = min(w, box[2] + margin), min(h, box[3] + margin)
            rgba = rgba.crop((x0, y0, x1, y1))
    rgba = rgba.resize((rgba.width * scale, rgba.height * scale), Image.Resampling.NEAREST)
    d = ImageDraw.Draw(rgba)

    def to_px(x: float, y: float) -> tuple[float, float]:
        cx, cy = m.world_to_cell(x, y)
        return (cx - x0) * scale, (h - cy - y0) * scale

    path = m.path
    if len(path) > 1:
        d.line([to_px(x, y) for x, y in path], fill=_PATH, width=max(1, scale // 2))
    r = 2 * scale
    ch = m.charger
    if ch:
        cx, cy = to_px(ch.x, ch.y)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_CHARGER, outline=(255, 255, 255))
    rob = pose or m.robot
    if rob and (rob.x or rob.y or not ch):
        cx, cy = to_px(rob.x, rob.y)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_ROBOT, outline=(255, 255, 255))
    font = _font(max(10, 3 * scale))
    for room in m.rooms:
        if room.label_x is None or room.label_y is None:
            continue
        tx, ty = to_px(room.label_x, room.label_y)
        d.text((tx, ty), room.name, fill=(20, 20, 20), font=font, anchor="mm",
               stroke_width=2, stroke_fill=(255, 255, 255))
    out = io.BytesIO()
    rgba.save(out, format="PNG", optimize=True)
    return out.getvalue()
