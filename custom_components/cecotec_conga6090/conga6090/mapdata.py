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
import unicodedata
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

# Dibujo por defecto: 4 px por celda y 8 celdas de margen alrededor del contenido
DEFAULT_SCALE = 4
DEFAULT_MARGIN = 8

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
    def view(self, *, scale: int = DEFAULT_SCALE, crop: bool = True, margin: int = DEFAULT_MARGIN) -> MapView:
        """Geometría del PNG que dibuja ``render_png`` con los mismos parámetros."""
        return MapView.for_map(self, scale=scale, crop=crop, margin=margin)

    def render_png(self, *, scale: int = DEFAULT_SCALE, pose: Pose | None = None, crop: bool = True,
                   margin: int = DEFAULT_MARGIN) -> bytes:
        """Dibuja el mapa y devuelve un PNG. Necesita Pillow."""
        return render_png(self, scale=scale, pose=pose, crop=crop, margin=margin)

    def room_outlines(self, *, tolerance: float = 1.0) -> dict[int, list[tuple[int, int]]]:
        """Contorno simplificado de cada estancia, en celdas de la rejilla (``roomChain``).

        Los puntos de ``roomChain`` son las celdas del borde de la estancia, en orden y formando
        un polígono cerrado. Se quitan los puntos que se desvían menos de ``tolerance`` celdas.
        """
        out: dict[int, list[tuple[int, int]]] = {}
        for chain in self.data.get("roomChain", []):
            pts = [(int(p.get("x", 0)), int(p.get("y", 0))) for p in chain.get("points", [])]
            if "roomId" in chain and len(pts) >= 3:
                out[int(chain["roomId"])] = simplify_polygon(pts, tolerance)
        return out

    # -- estancias en la rejilla
    def room_at_cell(self, cx: int, cy: int) -> int | None:
        """Estancia de la celda (también si está marcada como ya limpiada), o None."""
        w, h, g = self.width, self.height, self.grid
        if not (0 <= cx < w and 0 <= cy < h) or len(g) != w * h:
            return None
        return cell_room(g[cy * w + cx])

    def room_at(self, x: float, y: float) -> int | None:
        """Estancia en el punto ``(x, y)`` en metros del mapa, o None."""
        cx, cy = self.world_to_cell(x, y)
        return self.room_at_cell(int(cx), int(cy))

    def room_neighbours(self) -> dict[int, set[int]]:
        """Estancias que se tocan: por la rejilla (celdas contiguas) y por ``roomChain`` (``value``)."""
        known = {r.room_id for r in self.rooms}
        out: dict[int, set[int]] = {rid: set() for rid in known}

        def link(a: int | None, b: int | None) -> None:
            if a is not None and b is not None and a != b and a in out and b in out:
                out[a].add(b)
                out[b].add(a)

        for chain in self.data.get("roomChain", []):
            rid = chain.get("roomId")
            for p in chain.get("points", []):
                value = p.get("value")
                if isinstance(value, int) and value >= 0:
                    link(rid, cell_room(value) or value)
        w, h, g = self.width, self.height, self.grid
        if w and h and len(g) == w * h:
            rows = [y for y in range(h) if any(g[y * w:(y + 1) * w])]
            cols = [x for x in range(w) if any(g[x::w])]
            if not rows or not cols:
                return out
            for y in range(rows[0], rows[-1] + 1):
                row = y * w
                for x in range(cols[0], cols[-1] + 1):
                    a = cell_room(g[row + x])
                    if a is None:
                        continue
                    if x + 1 < w:
                        link(a, cell_room(g[row + x + 1]))
                    if y + 1 < h:
                        link(a, cell_room(g[row + w + x]))
        return out

    def split_line(self, start: tuple[float, float], end: tuple[float, float],
                   room_id: int | None = None) -> tuple[int, tuple[float, float], tuple[float, float]]:
        """Ajusta una línea dibujada para dividir una estancia, como hace la app.

        La app manda los extremos sobre el borde de la estancia. Aquí se prolonga la recta que
        pasa por ``start`` y ``end`` (metros) en los dos sentidos y se toma el tramo que queda dentro
        de la estancia y que más se solapa con lo dibujado. Si no se indica ``room_id``, se usa la
        estancia por la que pasa más trozo de la línea dibujada. Como la app (``NewSpliter``), los
        huecos de la estancia (muebles, obstáculos) cuentan como parte de ella: si no, la línea se
        quedaría en el primer obstáculo y el robot la rechaza (``result=-1``). Devuelve
        ``(room_id, inicio, fin)`` en metros.
        """
        (x0, y0), (x1, y1) = self.world_to_cell(*start), self.world_to_cell(*end)
        length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        if length < 2:
            raise ValueError("la línea es demasiado corta")
        dx, dy = (x1 - x0) / length, (y1 - y0) / length
        step = 0.5
        reach = float(max(self.width, self.height) * 2)
        n_before = int(reach / step)
        n_total = n_before + int((length + reach) / step)
        samples: list[tuple[float, int | None, float, float]] = []  # (t, estancia, x, y)
        for i in range(n_total + 1):
            t = -reach + i * step
            cx, cy = x0 + dx * t, y0 + dy * t
            samples.append((t, self.room_at_cell(int(cx), int(cy)), cx, cy))

        if room_id is None:
            inside: dict[int, int] = {}
            for t, rid, _, _ in samples:
                if rid is not None and 0 <= t <= length:
                    inside[rid] = inside.get(rid, 0) + 1
            if not inside:
                raise ValueError("la línea no pasa por ninguna estancia")
            room_id = max(inside, key=inside.__getitem__)

        # Tramos seguidos dentro de la estancia (con sus huecos rellenos); se elige el que más se
        # solapa con lo dibujado.
        filled = self.filled_room_cells(room_id)
        runs: list[tuple[int, int]] = []
        begin: int | None = None
        for i, (_, _, cx, cy) in enumerate(samples):
            inside = (int(cx), int(cy)) in filled
            if inside and begin is None:
                begin = i
            elif not inside and begin is not None:
                runs.append((begin, i - 1))
                begin = None
        if begin is not None:
            runs.append((begin, len(samples) - 1))

        def overlap(run: tuple[int, int]) -> float:
            a, b = samples[run[0]][0], samples[run[1]][0]
            return min(b, length) - max(a, 0.0)

        if not runs or overlap(best := max(runs, key=overlap)) <= 0:
            raise ValueError(f"la línea no cruza la estancia {room_id}")
        a, b = samples[best[0]], samples[best[1]]
        if b[0] - a[0] < 2:
            raise ValueError(f"la línea apenas toca la estancia {room_id}")
        # Celda del borde, como la app: celda * resolución + mínimo.
        p0 = self.cell_to_world(int(a[2]), int(a[3]))
        p1 = self.cell_to_world(int(b[2]), int(b[3]))
        return room_id, p0, p1

    def filled_room_cells(self, room_id: int) -> set[tuple[int, int]]:
        """Celdas de la estancia más los huecos que encierra (lo que no se alcanza desde fuera)."""
        w, h, g = self.width, self.height, self.grid
        cells = {(i % w, i // w) for i, v in enumerate(g) if cell_room(v) == room_id} if len(g) == w * h else set()
        if not cells:
            return cells
        x0 = min(x for x, _ in cells) - 1
        x1 = max(x for x, _ in cells) + 1
        y0 = min(y for _, y in cells) - 1
        y1 = max(y for _, y in cells) + 1
        outside: set[tuple[int, int]] = set()
        todo = [(x, y) for x in range(x0, x1 + 1) for y in (y0, y1)]
        todo += [(x, y) for y in range(y0, y1 + 1) for x in (x0, x1)]
        while todo:
            c = todo.pop()
            if c in outside or c in cells or not (x0 <= c[0] <= x1 and y0 <= c[1] <= y1):
                continue
            outside.add(c)
            x, y = c
            todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
        return {(x, y) for x in range(x0 + 1, x1) for y in range(y0 + 1, y1) if (x, y) not in outside}


def cell_room(value: int) -> int | None:
    """Id de estancia de un valor de la rejilla (10–49, o 60–99 si ya está limpiada)."""
    if ROOM_MIN <= value <= ROOM_MAX:
        return value
    if ROOM_MIN + CLEANED_OFFSET <= value <= ROOM_MAX + CLEANED_OFFSET:
        return value - CLEANED_OFFSET
    return None


@dataclass(frozen=True)
class MapView:
    """Recorte y escala de un PNG del mapa: pasa coordenadas del mundo (m) a píxeles.

    La rejilla se dibuja con el eje Y invertido (fila 0 de la imagen = celda ``sizeY - 1``),
    recortada a ``box`` (en celdas ya invertidas, fin exclusivo) y ampliada ``scale`` veces.
    """

    robot_map: RobotMap
    scale: int
    box: tuple[int, int, int, int]  # x0, y0, x1, y1

    @classmethod
    def for_map(cls, m: RobotMap, *, scale: int = DEFAULT_SCALE, crop: bool = True,
                margin: int = DEFAULT_MARGIN) -> MapView:
        w, h, grid = m.width, m.height, m.grid
        box = (0, 0, w, h)
        if crop and len(grid) == w * h:
            rows = [y for y in range(h) if grid[y * w:(y + 1) * w].strip(b"\0")]
            if rows:
                left = min(w - len(grid[y * w:(y + 1) * w].lstrip(b"\0")) for y in rows)
                right = max(len(grid[y * w:(y + 1) * w].rstrip(b"\0")) for y in rows)
                top, bottom = h - 1 - max(rows), h - min(rows)
                box = (max(0, left - margin), max(0, top - margin),
                       min(w, right + margin), min(h, bottom + margin))
        return cls(m, scale, box)

    @property
    def size(self) -> tuple[int, int]:
        """Tamaño del PNG en píxeles."""
        x0, y0, x1, y1 = self.box
        return (x1 - x0) * self.scale, (y1 - y0) * self.scale

    def cell_to_pixel(self, cx: float, cy: float) -> tuple[float, float]:
        """Coordenada continua de la rejilla (celda ``i`` ocupa ``[i, i+1)``) a píxel."""
        x0, y0 = self.box[0], self.box[1]
        return (cx - x0) * self.scale, (self.robot_map.height - cy - y0) * self.scale

    def world_to_pixel(self, x: float, y: float) -> tuple[float, float]:
        return self.cell_to_pixel(*self.robot_map.world_to_cell(x, y))

    def pixel_to_world(self, px: float, py: float) -> tuple[float, float]:
        x0, y0 = self.box[0], self.box[1]
        cx = px / self.scale + x0
        cy = self.robot_map.height - y0 - py / self.scale
        return self.robot_map.cell_to_world(cx, cy)


def simplify_polygon(points: list[tuple[int, int]], tolerance: float) -> list[tuple[int, int]]:
    """Ramer-Douglas-Peucker sobre un polígono cerrado (sin repetir el primer punto al final)."""
    if len(points) < 4 or tolerance <= 0:
        return list(points)
    first = points[0]
    far = max(range(len(points)), key=lambda i: (points[i][0] - first[0]) ** 2 + (points[i][1] - first[1]) ** 2)
    if far == 0:
        return [first]
    a = _rdp(points[:far + 1], tolerance)
    b = _rdp(points[far:] + [first], tolerance)
    return a[:-1] + b[:-1]


def _rdp(points: list[tuple[int, int]], tolerance: float) -> list[tuple[int, int]]:
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        (ax, ay), (bx, by) = points[i], points[j]
        dx, dy = bx - ax, by - ay
        norm = (dx * dx + dy * dy) ** 0.5
        best, idx = 0.0, -1
        for k in range(i + 1, j):
            px, py = points[k]
            d = abs(dy * (px - ax) - dx * (py - ay)) / norm if norm else ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            if d > best:
                best, idx = d, k
        if idx >= 0 and best > tolerance:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(points, keep) if k]


def card_attributes(m: RobotMap, *, scale: int = DEFAULT_SCALE, crop: bool = True, margin: int = DEFAULT_MARGIN,
                    names: dict[int, str] | None = None) -> dict[str, Any]:
    """Atributos para la tarjeta «Xiaomi Vacuum Map Card» (``map_source: camera: image.…``).

    Coordenadas del robot («vacuum» en la tarjeta) en milímetros del mundo, eje Y hacia arriba.
    ``calibration_points`` empareja tres puntos con su píxel en el PNG de ``render_png`` con los
    mismos parámetros. ``rooms`` es el formato del «Xiaomi Cloud Map Extractor»: por id, nombre,
    contorno y posición de la etiqueta.
    """
    view = m.view(scale=scale, crop=crop, margin=margin)
    width, height = view.size
    calibration = []
    for px, py in ((0, 0), (width, 0), (0, height)):
        wx, wy = view.pixel_to_world(px, py)
        vx, vy = round(wx * 1000), round(wy * 1000)
        mx, my = view.world_to_pixel(vx / 1000, vy / 1000)
        calibration.append({"vacuum": {"x": vx, "y": vy}, "map": {"x": round(mx, 2) + 0.0, "y": round(my, 2) + 0.0}})

    def cell_mm(cx: float, cy: float) -> list[int]:
        wx, wy = m.cell_to_world(cx + 0.5, cy + 0.5)  # centro de la celda
        return [round(wx * 1000), round(wy * 1000)]

    labels = {r.room_id: r for r in m.rooms}
    rooms: dict[str, dict[str, Any]] = {}
    for room_id, outline in sorted(m.room_outlines().items()):
        room = labels.get(room_id)
        name = (names or {}).get(room_id) or (room.name if room else f"Estancia {room_id}")
        entry: dict[str, Any] = {"name": name, "outline": [cell_mm(x, y) for x, y in outline]}
        if room and room.label_x is not None and room.label_y is not None:
            entry["x"], entry["y"] = round(room.label_x * 1000), round(room.label_y * 1000)
        rooms[str(room_id)] = entry
    return {"calibration_points": calibration, "rooms": rooms}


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
    """Fuente para los nombres y si admite tildes (la de Pillow por defecto no las tiene)."""
    from PIL import ImageFont

    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf",
                 "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/ttf-dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size), True
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size), False
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default(), False


def _ascii(text: str) -> str:
    """«Salón» → «Salon», para fuentes sin tildes."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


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


def parse_history_map(data: bytes) -> RobotMap:
    """Mapa de una limpieza del historial (lo que sirve ``nas/downLoad``).

    Aunque se llame ``….png``, es el mapa de esa limpieza en protobuf (``RobotMap``, ``mapType`` 3)
    comprimido con zlib: rejilla, estancias, base, recorrido y dónde acabó el robot. La app lo dibuja.
    """
    try:
        raw = zlib.decompress(data)
    except zlib.error as err:
        raise ValueError(f"no es un mapa comprimido ({len(data)} bytes, empieza por {data[:8].hex(' ')})") from err
    m = RobotMap.from_protobuf(raw)
    if not m.is_valid():
        raise ValueError("el mapa del historial no trae rejilla")
    return m


def history_image(data: bytes, *, scale: int = DEFAULT_SCALE) -> tuple[bytes, str]:
    """Imagen de una limpieza del historial: ``(datos, tipo MIME)``.

    Si el servidor manda una imagen se devuelve tal cual; si manda el mapa (lo normal), se dibuja.
    Necesita Pillow y tarda: no llamarla desde el bucle de asyncio.
    """
    if kind := image_type(data):
        return data, kind
    return parse_history_map(data).render_png(scale=scale), "image/png"


def render_png(m: RobotMap, *, scale: int = DEFAULT_SCALE, pose: Pose | None = None, crop: bool = True,
               margin: int = DEFAULT_MARGIN) -> bytes:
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

    view = m.view(scale=scale, crop=crop, margin=margin)
    if view.box != (0, 0, w, h):
        rgba = rgba.crop(view.box)
    rgba = rgba.resize(view.size, Image.Resampling.NEAREST)
    d = ImageDraw.Draw(rgba)
    to_px = view.world_to_pixel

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
    font, unicode_ok = _font(max(10, 3 * scale))
    for room in m.rooms:
        if room.label_x is None or room.label_y is None:
            continue
        tx, ty = to_px(room.label_x, room.label_y)
        d.text((tx, ty), room.name if unicode_ok else _ascii(room.name), fill=(20, 20, 20), font=font, anchor="mm",
               stroke_width=2, stroke_fill=(255, 255, 255))
    out = io.BytesIO()
    rgba.save(out, format="PNG", optimize=True)
    return out.getvalue()
