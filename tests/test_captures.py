"""Comprueba la librería contra las capturas reales de la app (solo en local).

Las capturas están en ``captures/`` (fuera de git). Si no existen, o no está mitmproxy,
estas pruebas se saltan. No imprimen datos personales.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conga6090 import const
from conga6090.client import _prefs_from_orders, build_room_clean_order
from conga6090.mapdata import FRAME_LIVE_MAP, FRAME_POSE, FRAME_SAVED_MAPS, parse_frame
from conga6090.models import CleaningRecord, Device, RobotStatus

CAPTURES = sorted((Path(__file__).resolve().parent.parent / "captures").glob("conga-*.flow"))
pytestmark = pytest.mark.skipif(not CAPTURES, reason="no hay capturas locales")


def _messages() -> list[Any]:
    mitm_io = pytest.importorskip("mitmproxy.io")
    from mitmproxy import http

    out = []
    for path in CAPTURES:
        with open(path, "rb") as fh:
            for fl in mitm_io.FlowReader(fh).stream():
                if isinstance(fl, http.HTTPFlow) and fl.websocket:
                    out.extend(fl.websocket.messages)
    return out


def _j(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) and v[:1] in ("{", "[") else v


@pytest.fixture(scope="module")
def msgs() -> list[Any]:
    return _messages()


def _sent(msgs: list[Any], control: str) -> list[dict[str, Any]]:
    out = []
    for m in msgs:
        if m.from_client and m.type.name == "TEXT":
            o = json.loads(m.content)
            c = _j(o["content"])
            if isinstance(c, dict) and isinstance(c.get("data"), dict) and c["data"].get("control") == control:
                out.append(c["data"])
    return out


def _pushes(msgs: list[Any]) -> list[dict[str, Any]]:
    out = []
    for m in msgs:
        if not m.from_client and m.type.name == "TEXT":
            o = json.loads(m.content)
            if o.get("tag") == const.TAG_TO_BIND:
                out.append(_j(o["content"]))
    return out


def test_all_binary_frames_decode(msgs: list[Any]) -> None:
    kinds = {FRAME_POSE: 0, FRAME_LIVE_MAP: 0, FRAME_SAVED_MAPS: 0}
    for m in msgs:
        if m.type.name != "BINARY":
            continue
        f = parse_frame(m.content)
        kinds[f.type] += 1
        for mp in f.maps:
            assert mp.is_valid()
            assert len(mp.rooms) == 6
    assert all(kinds.values()), kinds


def test_rendering_real_map(msgs: list[Any]) -> None:
    pytest.importorskip("PIL")
    for m in msgs:
        if m.type.name == "BINARY":
            f = parse_frame(m.content)
            if f.type == FRAME_LIVE_MAP:
                assert f.maps[0].render_png()[:8] == b"\x89PNG\r\n\x1a\n"
                return


def test_status_pushes_parse(msgs: list[Any]) -> None:
    states = {RobotStatus.from_push(p).state for p in _pushes(msgs) if "workMode" in p}
    assert {"docked", "cleaning", "paused", "returning"} <= states


def test_requests_match_app(msgs: list[Any]) -> None:
    assert _sent(msgs, "get_status")[0] == {"control": "get_status", **const.DEVICE_CTRL_BASE}
    modes = {(d["type"], d["value"]) for d in _sent(msgs, "set_mode")}
    assert {(0, 1), (0, 2), (3, 1)} <= modes
    for d in _sent(msgs, "set_mode"):
        base = dict(const.DEVICE_CTRL_BASE, type=d["type"], value=d["value"])
        assert d == {"control": "set_mode", **base}


def test_room_clean_order_matches_app(msgs: list[Any]) -> None:
    sent_orders = _sent(msgs, "setRoomCleanPlan")
    if not sent_orders:
        pytest.skip("la captura no tiene setRoomCleanPlan")
    app_order = sent_orders[0]["order"]
    rooms = None
    for m in msgs:
        if m.type.name == "BINARY":
            f = parse_frame(m.content)
            if f.type == FRAME_LIVE_MAP:
                rooms = f.maps[0].rooms
                break
    orders = [p for p in _pushes(msgs) if p.get("control") == "getOrder6090"]
    prefs = _prefs_from_orders(orders[0]["orders"]) if orders else {}
    assert rooms is not None
    assert build_room_clean_order(rooms, prefs) == app_order


def _responses(msgs: list[Any], service: str) -> list[Any]:
    out = []
    for m in msgs:
        if not m.from_client and m.type.name == "TEXT":
            o = json.loads(m.content)
            if o.get("service", "").split("?")[0] == service and "result" in o:
                out.append(o["result"])
    return out


def test_real_device_list_parses(msgs: list[Any]) -> None:
    result = _j(_responses(msgs, const.SVC_USER_BIND)[0])
    devices = [Device.from_bind(d) for d in result]
    assert devices and devices[0].robot_id > 0 and devices[0].firmware.startswith("S")
    assert devices[0].last_status is not None


def test_real_history_parses(msgs: list[Any]) -> None:
    result = _j(_responses(msgs, const.SVC_HISTORY)[0])
    rows = _j(result["data"])
    records = [CleaningRecord.from_api(r) for r in rows]
    assert len(records) >= 5 and all(r.duration_min >= 0 for r in records)
