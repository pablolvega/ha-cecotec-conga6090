from __future__ import annotations

import io
import zlib

import pytest

from conga6090.mapdata import FRAME_LIVE_MAP, FRAME_POSE, FRAME_SAVED_MAPS, RobotMap, parse_frame
from tests.fakes import ROBOT_ID, frame, live_map_frame, make_robot_map, pose_frame, saved_maps_frame


def test_live_map_frame() -> None:
    f = parse_frame(live_map_frame())
    assert f.type == FRAME_LIVE_MAP
    assert f.robot_id == ROBOT_ID
    m = f.maps[0]
    assert m.is_valid() and m.is_live
    assert (m.width, m.height, m.map_id) == (40, 40, 99)
    assert [(r.room_id, r.name) for r in m.rooms] == [(10, "Salón"), (11, "Cocina")]
    assert m.charger is not None and m.charger.y == pytest.approx(-0.6)
    assert m.robot is not None and m.robot.phi == pytest.approx(1.0)
    assert len(m.path) == 11


def test_saved_maps_frame() -> None:
    f = parse_frame(saved_maps_frame(map_id=1234))
    assert f.type == FRAME_SAVED_MAPS
    assert len(f.maps) == 1 and f.maps[0].map_id == 1234 and not f.maps[0].is_live


def test_pose_frame() -> None:
    f = parse_frame(pose_frame(-0.29, -0.35, 0.09))
    assert f.type == FRAME_POSE
    assert f.pose is not None
    assert (f.pose.x, f.pose.y, f.pose.phi) == pytest.approx((-0.29, -0.35, 0.09), abs=1e-5)


def test_empty_map_is_invalid() -> None:
    f = parse_frame(frame(1, zlib.compress(b"")))
    assert not f.maps[0].is_valid()


def test_bad_frames() -> None:
    with pytest.raises(ValueError):
        parse_frame(b"\x02\x00")
    with pytest.raises(ValueError):
        parse_frame(frame(7, b""))


def test_coordinates_roundtrip() -> None:
    m = RobotMap.from_protobuf(make_robot_map())
    cx, cy = m.world_to_cell(0.25, -0.5)
    assert m.cell_to_world(cx, cy) == pytest.approx((0.25, -0.5))


def test_render_png() -> None:
    from PIL import Image

    m = RobotMap.from_protobuf(make_robot_map(size=60))  # contenido en 5..35, sobra borde
    png = m.render_png(scale=3)
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG" and img.mode == "RGBA"
    # contenido en celdas 5..34: recorte de 0 (5-8, limitado al borde) a 35+8=43, a escala 3
    assert img.size == (43 * 3, 43 * 3)
    assert img.getpixel((0, 0))[3] == 0  # fondo transparente


# ---------------------------------------------------------------- calibración para la tarjeta

def _affine(points: list[dict]) -> callable:
    """Transformación afín (mm del robot -> píxel) a partir de 3 puntos, como la tarjeta."""
    (a, b, c) = points
    ax, ay = a["vacuum"]["x"], a["vacuum"]["y"]
    ux, uy = b["vacuum"]["x"] - ax, b["vacuum"]["y"] - ay
    vx, vy = c["vacuum"]["x"] - ax, c["vacuum"]["y"] - ay
    det = ux * vy - uy * vx

    def to_px(x: float, y: float) -> tuple[float, float]:
        dx, dy = x - ax, y - ay
        s = (dx * vy - dy * vx) / det
        t = (ux * dy - uy * dx) / det
        return tuple(a["map"][k] + s * (b["map"][k] - a["map"][k]) + t * (c["map"][k] - a["map"][k])
                     for k in ("x", "y"))

    return to_px


# Celda marcada como pared en la mitad de arriba de la estancia 10 (y alta = arriba en el PNG)
MARK = (8, 30)


def _marked_map(size: int = 60) -> RobotMap:
    return RobotMap.from_protobuf(make_robot_map(size=size, marks={MARK: 255}))


@pytest.mark.parametrize(("scale", "margin", "size"), [(4, 8, 60), (3, 2, 60), (5, 0, 40)])
def test_world_point_lands_on_png_pixel(scale: int, margin: int, size: int) -> None:
    from PIL import Image

    from conga6090.mapdata import _WALL

    m = _marked_map(size)
    png = Image.open(io.BytesIO(m.render_png(scale=scale, margin=margin)))
    view = m.view(scale=scale, margin=margin)
    assert png.size == view.size
    # centro de la celda marcada, en metros
    wx, wy = m.cell_to_world(MARK[0] + 0.5, MARK[1] + 0.5)
    px, py = view.world_to_pixel(wx, wy)
    assert png.getpixel((int(px), int(py)))[:3] == _WALL
    # una celda más abajo en el mundo es una fila más abajo en el PNG, y ya es suelo
    below = view.world_to_pixel(wx, wy - 0.05)
    assert below[1] == pytest.approx(py + scale)
    assert png.getpixel((int(below[0]), int(below[1])))[:3] != _WALL
    # ida y vuelta
    assert view.pixel_to_world(px, py) == pytest.approx((wx, wy))


def test_calibration_points_match_png() -> None:
    from PIL import Image

    from conga6090.mapdata import _WALL, card_attributes

    m = _marked_map()
    png = Image.open(io.BytesIO(m.render_png()))
    attrs = card_attributes(m)
    points = attrs["calibration_points"]
    assert len(points) == 3
    assert all(isinstance(p["vacuum"]["x"], int) and isinstance(p["vacuum"]["y"], int) for p in points)
    to_px = _affine(points)
    wx, wy = m.cell_to_world(MARK[0] + 0.5, MARK[1] + 0.5)
    px, py = to_px(wx * 1000, wy * 1000)
    assert (px, py) == pytest.approx(m.view().world_to_pixel(wx, wy), abs=0.05)
    assert png.getpixel((int(px), int(py)))[:3] == _WALL
    # las esquinas del PNG están dentro de la calibración
    assert points[0]["map"] == {"x": 0.0, "y": 0.0}
    assert (points[1]["map"]["x"], points[2]["map"]["y"]) == png.size


def test_calibration_follows_map_change() -> None:
    from conga6090.mapdata import card_attributes

    small = card_attributes(RobotMap.from_protobuf(make_robot_map(size=40)))
    big = card_attributes(RobotMap.from_protobuf(make_robot_map(size=60)))
    assert small["calibration_points"] != big["calibration_points"]


def test_room_outlines_for_card() -> None:
    from conga6090.mapdata import card_attributes

    m = RobotMap.from_protobuf(make_robot_map())
    # el borde del rectángulo se simplifica a sus 4 esquinas, en celdas
    assert sorted(m.room_outlines()[10]) == [(6, 6), (6, 33), (19, 6), (19, 33)]
    rooms = card_attributes(m, names={11: "Cocina nueva"})["rooms"]
    assert set(rooms) == {"10", "11"}
    assert rooms["10"]["name"] == "Salón" and rooms["11"]["name"] == "Cocina nueva"
    # centro de la celda (6, 6) en mm: -1 m + 6,5 × 0,05 m
    assert [-675, -675] in rooms["10"]["outline"]
    assert (rooms["10"]["x"], rooms["10"]["y"]) == (-400, 0)
    # la etiqueta cae dentro del contorno, ya en píxeles
    view = m.view()
    xs, ys = zip(*(view.world_to_pixel(x / 1000, y / 1000) for x, y in rooms["10"]["outline"]))
    lx, ly = view.world_to_pixel(-0.4, 0)
    assert min(xs) < lx < max(xs) and min(ys) < ly < max(ys)


def test_simplify_polygon() -> None:
    from conga6090.mapdata import simplify_polygon

    square = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1)]
    assert sorted(simplify_polygon(square, 0.5)) == [(0, 0), (0, 2), (2, 0), (2, 2)]
    assert simplify_polygon(square[:3], 0.5) == square[:3]


def test_split_line_crosses_obstacles_inside_room() -> None:
    # Obstáculo (pared) dentro de la estancia 10, en mitad de la línea: la app lo ignora
    marks = {(x, y): 255 for x in range(10, 13) for y in range(18, 23)}
    m = RobotMap.from_protobuf(make_robot_map(marks=marks))
    # Línea horizontal por y = 20 (celda), de x = 7 a 10: se alarga hasta los bordes de la 10 (6..19)
    y = -1.0 + 20 * 0.05
    room, p0, p1 = m.split_line((-1.0 + 7 * 0.05, y), (-1.0 + 10 * 0.05, y))
    assert room == 10
    assert p0[0] == pytest.approx(-1.0 + 6 * 0.05) and p1[0] == pytest.approx(-1.0 + 19 * 0.05)
    assert (11, 20) in m.filled_room_cells(10) and (25, 20) not in m.filled_room_cells(10)


def test_history_file_is_a_compressed_map() -> None:
    """El «.png» del historial es el mapa de esa limpieza comprimido: se dibuja."""
    import zlib

    from conga6090.mapdata import history_image, image_type, parse_history_map

    from tests.fakes import history_file

    m = parse_history_map(history_file())
    assert m.width == 40 and [r.name for r in m.rooms] == ["Salón", "Cocina"] and m.path
    png, kind = history_image(history_file())
    assert kind == "image/png" and png.startswith(b"\x89PNG")
    # Si algún día manda una imagen de verdad, se sirve tal cual
    jpeg = b"\xff\xd8\xff\xe0" + b"\0" * 8
    assert history_image(jpeg) == (jpeg, "image/jpeg")
    assert image_type(b"<html>") is None
    with pytest.raises(ValueError, match="no es un mapa"):
        history_image(b"<html>")
    with pytest.raises(ValueError, match="rejilla"):
        history_image(zlib.compress(b""))
