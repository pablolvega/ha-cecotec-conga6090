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
