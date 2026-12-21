"""Pruebas del cliente contra un servidor WebSocket simulado (sin tocar Cecotec)."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
import pytest

from conga6090 import (
    EVENT_KICKED,
    EVENT_MAP,
    EVENT_STATUS,
    CongaAuthError,
    CongaClient,
    CongaError,
    const,
)
from tests.fakes import HISTORY_IMAGE, PASSWORD, ROBOT_ID, TOKEN, USER_ID, USERNAME, FakeCloud, history_file

Body = Callable[[FakeCloud, aiohttp.ClientSession], Awaitable[None]]


def run(body: Body) -> FakeCloud:
    async def main() -> FakeCloud:
        cloud = FakeCloud()
        await cloud.start()
        try:
            async with aiohttp.ClientSession() as http:
                await asyncio.wait_for(body(cloud, http), 15)
        finally:
            await cloud.stop()
        return cloud

    return asyncio.run(main())


def sent(cloud: FakeCloud, service: str) -> list[dict[str, Any]]:
    return [json.loads(r["content"]) if r["content"] else None
            for r in cloud.requests if r["service"].split("?")[0] == service]


def test_login_with_password_then_token() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            assert c.connected and c.token == TOKEN and c.user_id == USER_ID
            assert c.bind_list == [ROBOT_ID]
        # Segunda vez, solo con el token: no necesita contraseña
        async with CongaClient(http, USERNAME, token=TOKEN, user_id=USER_ID, ws_url=cloud.url) as c:
            assert c.connected

    cloud = run(body)
    assert cloud.logins == {"password": 1, "token": 1}
    login = sent(cloud, const.SVC_LOGIN)[0]
    assert login["factoryId"] == 1003 and login["projectType"] == "android-es.cecotec.s6090"
    tok = sent(cloud, const.SVC_LOGIN_TOKEN)[0]
    assert tok["factoryId"] == "1003" and tok["lang"] == "es" and tok["userId"] == USER_ID


def test_bad_password_and_expired_token() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        with pytest.raises(CongaAuthError):
            await CongaClient(http, USERNAME, "mala", ws_url=cloud.url).connect()
        # token caducado y sin contraseña -> error de autenticación (la CLI pedirá la contraseña)
        with pytest.raises(CongaAuthError):
            await CongaClient(http, USERNAME, token="viejo", user_id=USER_ID, ws_url=cloud.url).connect()
        # token caducado con contraseña -> vuelve a entrar con contraseña
        c = CongaClient(http, USERNAME, PASSWORD, token="viejo", user_id=USER_ID, ws_url=cloud.url)
        await c.connect()
        assert c.token == TOKEN
        await c.close()

    run(body)


def test_devices_status_and_history() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            devices = await c.get_devices()
            assert devices[0].robot_id == ROBOT_ID and devices[0].online
            st = await c.get_status(ROBOT_ID)
            assert st.state == "docked" and st.battery == 100
            # Segunda consulta dentro de 30 s: se reutiliza, sin pedir al robot
            await c.get_status(ROBOT_ID)
            hist = await c.get_history(ROBOT_ID)
            assert hist[0].duration_min == 50
            assert (hist[0].wind_power, hist[0].water_level, hist[0].map_name) == (3, 12, "Casa")
            assert hist[0].image_path == HISTORY_IMAGE

    cloud = run(body)
    controls = [cmd["control"] for cmd in cloud.commands]
    assert controls == ["lock_device", "get_status"]
    assert cloud.commands[0]["userid"] == USER_ID
    status_req = cloud.commands[1]
    assert status_req == {"control": "get_status", **const.DEVICE_CTRL_BASE}
    q = [r["service"] for r in cloud.requests if r["service"].startswith(const.SVC_HISTORY)][0]
    assert f"robotId={ROBOT_ID}" in q and "pageSize=2000" in q


def test_map_rooms_and_pose() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            events: list[str] = []
            c.add_listener(lambda ev, rid, data: events.append(ev))
            m = await c.get_map(ROBOT_ID)
            assert [r.name for r in m.rooms] == ["Salón", "Cocina"]
            assert c.poses[ROBOT_ID].phi == pytest.approx(0.3)
            assert [r.room_id for r in await c.get_rooms(ROBOT_ID)] == [10, 11]
            saved = await c.get_saved_maps(ROBOT_ID, [99])
            assert saved[0].map_id == 99
            assert EVENT_MAP in events

    cloud = run(body)
    get_map = next(cmd for cmd in cloud.commands if cmd["control"] == "get_map")
    assert get_map == {"control": "get_map", "start_index": 0, "end_index": 0, "taskid": 0,
                       "mask": 1, "mapid": 0, "type": 0, "maplist": None}


def test_empty_map_is_rejected_and_cache_kept() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url, min_query_interval=0) as c:
            good = await c.get_map(ROBOT_ID)
            cloud.send_empty_map = True
            with pytest.raises(CongaError):
                await c.get_map(ROBOT_ID, timeout=1)
            assert c.maps[ROBOT_ID] is good  # el último mapa bueno sigue ahí

    run(body)


def test_clean_rooms_payload() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.clean_rooms(ROBOT_ID, [11, 10])
            await c.clean_all(ROBOT_ID)
            with pytest.raises(CongaError, match="desconocidas"):
                await c.clean_rooms(ROBOT_ID, [55])

    cloud = run(body)
    plans = [cmd for cmd in cloud.commands if cmd["control"] == "setRoomCleanPlan"]
    assert len(plans) == 2
    order = plans[0]["order"]
    assert {k: v for k, v in order.items() if k != "roomPer"} == {
        "arealist": [], "day_time": 0, "enable": 0, "mapid": 0, "orderid": 0, "repeat": 0,
        "virwallList": [], "weekday": 0}
    assert [r["room_id"] for r in order["roomPer"]] == [11, 10]
    # Estancia 10: preferencias copiadas de la programación; 11: valores por defecto
    r11, r10 = order["roomPer"]
    assert (r10["windpower"], r10["waterlevel"], r10["twiceclean"]) == (1, 20, 1)
    assert (r11["windpower"], r11["waterlevel"], r11["twiceclean"]) == (2, 10, 0)
    assert set(r10) == {"carpet", "cleanmode", "isDone", "isExist", "isExpland", "room_id",
                        "room_material", "room_name", "room_type", "sweep_mode", "twiceclean",
                        "waterlevel", "windpower"}
    assert [r["room_id"] for r in plans[1]["order"]["roomPer"]] == [10, 11]
    # getOrder6090 solo una vez (se cachea)
    assert sum(cmd["control"] == "getOrder6090" for cmd in cloud.commands) == 1


def test_set_mode_commands() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.pause(ROBOT_ID)
            await c.resume(ROBOT_ID)
            await c.return_to_base(ROBOT_ID)
            await c.stop(ROBOT_ID)

    cloud = run(body)
    modes = [(cmd["type"], cmd["value"], cmd["ctrltype"]) for cmd in cloud.commands
             if cmd["control"] == "set_mode"]
    assert modes == [(0, 2, -1), (0, 1, -1), (3, 1, -1), (0, 0, -1)]


def test_status_push_and_kick_out_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(const, "RECONNECT_MIN_DELAY", 0.05)
    monkeypatch.setattr(const, "RECONNECT_AFTER_KICK", 0.3)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        c = CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url, auto_reconnect=True)
        events: list[str] = []
        c.add_listener(lambda ev, rid, data: events.append(ev))
        await c.connect()
        await cloud.push_status(workMode=1, chargeStatus=0)
        for _ in range(50):
            if ROBOT_ID in c.status:
                break
            await asyncio.sleep(0.02)
        assert c.status[ROBOT_ID].state == "cleaning" and EVENT_STATUS in events
        await cloud.kick_out()
        await asyncio.sleep(0.05)
        # Justo después del kick_out no se reconecta al consultar: hay que esperar
        with pytest.raises(CongaError, match="reintentará"):
            await c.get_devices()
        assert cloud.connections == 1
        for _ in range(100):
            if cloud.connections == 2 and c.connected:
                break
            await asyncio.sleep(0.02)
        assert EVENT_KICKED in events and c.connected
        await c.close()

    cloud = run(body)
    # Reconectó con el token, sin volver a mandar la contraseña
    assert cloud.logins == {"password": 1, "token": 1}


def test_user_action_reconnects_during_kick_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(const, "RECONNECT_AFTER_KICK", 30.0)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        c = CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url, auto_reconnect=True)
        await c.connect()
        await cloud.kick_out()
        await asyncio.sleep(0.05)
        assert c.kicked and 25 < c.retry_in <= 30
        # Una consulta espera...
        with pytest.raises(CongaError, match="otra sesión"):
            await c.get_devices()
        # ...pero una orden del usuario reconecta en el momento
        await c.return_to_base(ROBOT_ID)
        assert c.connected and cloud.connections == 2 and not c.kicked
        # Otra expulsión enseguida: la espera se dobla
        await cloud.kick_out()
        await asyncio.sleep(0.05)
        assert c.kick_streak == 2 and 55 < c.retry_in <= 60
        await c.close()

    run(body)


def test_second_kick_keeps_its_own_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expulsión, orden del usuario, otra expulsión: no se reconecta al acabar la primera espera."""
    monkeypatch.setattr(const, "RECONNECT_MIN_DELAY", 0.05)
    monkeypatch.setattr(const, "RECONNECT_AFTER_KICK", 0.4)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        c = CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url, auto_reconnect=True)
        await c.connect()
        await cloud.kick_out()
        await asyncio.sleep(0.2)
        await c.return_to_base(ROBOT_ID)  # reconecta con la primera espera aún en marcha
        await cloud.kick_out()
        await asyncio.sleep(0.5)  # acaba la primera espera (0,4 s), no la segunda (0,8 s)
        assert not c.connected and cloud.connections == 2
        for _ in range(100):
            if c.connected:
                break
            await asyncio.sleep(0.02)
        assert c.connected and cloud.connections == 3
        await c.close()

    run(body)


def test_kick_without_heartbeat_reconnects_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """kick_out 1 (no llegó el latido) no es otra sesión: se reconecta sin la espera larga."""
    monkeypatch.setattr(const, "RECONNECT_MIN_DELAY", 0.05)
    monkeypatch.setattr(const, "RECONNECT_AFTER_KICK", 30.0)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        c = CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url, auto_reconnect=True)
        events: list[str] = []
        c.add_listener(lambda ev, rid, data: events.append(ev))
        await c.connect()
        await cloud.kick_out(1)
        for _ in range(100):
            if cloud.connections == 2 and c.connected:
                break
            await asyncio.sleep(0.02)
        assert c.connected and not c.kicked and c.kick_streak == 0
        assert EVENT_KICKED not in events
        await c.close()

    run(body)


def test_heartbeat_like_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(const, "HEARTBEAT_INTERVAL", 0.05)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url):
            await asyncio.sleep(0.2)

    cloud = run(body)
    beats = [r for r in cloud.requests if r["service"] == "heart-beat"]
    assert len(beats) >= 2
    assert beats[0] == {"traceId": "0", "method": "", "service": "heart-beat", "content": ""}


def test_robot_command_passthrough() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            reply = await c.robot_command(ROBOT_ID, "set_mode", {"type": 6, "value": 0})
            assert reply is not None and reply["control"] == "set_mode"
            assert await c.robot_command(ROBOT_ID, "set_preference", {"type": 1, "value": 2, "wait": False}) is None

    cloud = run(body)
    cmds = [cmd for cmd in cloud.commands if cmd["control"] in ("set_mode", "set_preference")]
    assert cmds[0] == {"control": "set_mode", "type": 6, "value": 0}
    assert cmds[1] == {"control": "set_preference", "type": 1, "value": 2}


def test_parse_bind_list_formats() -> None:
    from conga6090.client import _parse_id_list

    assert _parse_id_list('["137"]') == [137]  # formato real
    assert _parse_id_list(["137", 8]) == [137, 8]
    assert _parse_id_list("137,8") == [137, 8]
    assert _parse_id_list(None) == []


def test_split_and_merge_rooms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("conga6090.client.ROOM_EDIT_MAP_DELAY", 0)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            # Línea corta dentro de la estancia 10 (x de -0.7 a 0.0 m): se alarga hasta sus bordes.
            m = await c.split_room(ROBOT_ID, (-0.5, -0.2), (-0.3, -0.2))
            assert [r.room_id for r in m.rooms] == [10, 11, 12]
            with pytest.raises(CongaError, match="no pasa por ninguna"):
                await c.split_room(ROBOT_ID, (-3.0, -3.0), (-2.0, -3.0))
            with pytest.raises(CongaError, match="al menos dos"):
                await c.merge_rooms(ROBOT_ID, [10])
            with pytest.raises(CongaError, match="desconocidas"):
                await c.merge_rooms(ROBOT_ID, [10, 40])
            m = await c.merge_rooms(ROBOT_ID, [11, 10])
            assert [r.room_id for r in m.rooms] == [10]

    cloud = run(body)
    split = next(cmd for cmd in cloud.commands if cmd["control"] == "splitRoom")
    assert split["mapId"] == 99 and split["roomId"] == 10
    assert split["startX"] == pytest.approx(-0.7) and split["endX"] == pytest.approx(-0.05)
    assert split["startY"] == split["endY"] == pytest.approx(-0.25)
    merge = next(cmd for cmd in cloud.commands if cmd["control"] == "mergeRooms")
    assert merge == {"control": "mergeRooms", "mapId": 99, "roomsId": [[10, 11]]}


def test_room_neighbours() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        cloud.map_layout = "split"  # 12 abajo a la izquierda: toca a la 10 y a la 11
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            m = await c.get_map(ROBOT_ID)
            assert m.room_neighbours() == {10: {11, 12}, 11: {10, 12}, 12: {10, 11}}

    run(body)


def test_clean_zones_payload() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.clean_zones(ROBOT_ID, [(0.5, 0.4, -0.5, -0.2)], twice_clean=True)
            with pytest.raises(CongaError, match="pequeña"):
                await c.clean_zones(ROBOT_ID, [(0, 0, 0.1, 1)])
            with pytest.raises(CongaError, match="no válida"):
                await c.clean_zones(ROBOT_ID, [(0, 0, 1)])

    cloud = run(body)
    controls = [cmd["control"] for cmd in cloud.commands if cmd["control"] in ("setRoomCleanPlan", "set_mode", "set_area")]
    # Robot parado: primero una limpieza de la estancia que se pausa, luego la zona.
    assert controls[:4] == ["setRoomCleanPlan", "set_mode", "set_area", "set_mode"]
    assert cloud.work_mode == 30
    area = next(cmd for cmd in cloud.commands if cmd["control"] == "set_area")
    zone_id = area["virwallList"][0].pop("ID")
    assert 0 < zone_id < 1 << 24  # aleatorio, como la app
    assert area == {"control": "set_area", "map_head_id": 99, "clean_plan_id": 0, "VirwallCount": 1,
                    "virwallList": [{
                        "Count": 4, "Type": 201,
                        "PointList": [{"PointX": "-0.5", "PointY": "0.4"}, {"PointX": "-0.5", "PointY": "-0.2"},
                                      {"PointX": "0.5", "PointY": "-0.2"}, {"PointX": "0.5", "PointY": "0.4"}]}]}
    modes = [(cmd["type"], cmd["value"]) for cmd in cloud.commands if cmd["control"] == "set_mode"]
    assert modes[:2] == [(0, 2), (6, 1)]


def test_clean_zones_from_paused_skips_room_start() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        cloud.work_mode = 4
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.clean_zones(ROBOT_ID, [(0.5, 0.4, -0.5, -0.2)])

    cloud = run(body)
    controls = [cmd["control"] for cmd in cloud.commands]
    assert "setRoomCleanPlan" not in controls and cloud.work_mode == 30


def test_clean_zones_do_not_block_renaming() -> None:
    from conga6090.client import _clean_zones_only, build_map_plan
    from conga6090.mapdata import RobotMap

    base = {"mapHead": {"mapHeadId": 5}, "roomDataInfo": [{"roomId": 10, "roomName": "A"}]}
    zone = RobotMap(data={**base, "areasInfo": [{"type": 200, "points": []}]})
    nogo = RobotMap(data={**base, "areasInfo": [{"type": 3, "points": []}]})
    wall = RobotMap(data={**base, "virtualWalls": [{"type": 1, "points": []}]})
    assert _clean_zones_only(zone) and not _clean_zones_only(nogo) and not _clean_zones_only(wall)
    assert build_map_plan(zone, {10: "B"})["roomInfo"][0]["roomName"] == "B"
    for m in (nogo, wall):
        with pytest.raises(CongaError, match="paredes virtuales"):
            build_map_plan(m, {10: "B"})


@pytest.mark.parametrize("code", [1, 5])
def test_concurrent_orders_after_kick_share_one_connection(monkeypatch: pytest.MonkeyPatch, code: int) -> None:
    """Tras un kick_out (con el socket aún abierto) dos órdenes a la vez: una sola conexión y sin fallos."""
    monkeypatch.setattr(const, "RECONNECT_MIN_DELAY", 0.05)
    monkeypatch.setattr(const, "RECONNECT_AFTER_KICK", 0.05)

    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        c = CongaClient(http, USERNAME, token=TOKEN, user_id=USER_ID, password=PASSWORD,
                        ws_url=cloud.url, auto_reconnect=True)
        await c.connect()
        kick = asyncio.create_task(cloud.kick_out(code, close_after=0.3))
        await asyncio.sleep(0.05)  # el aviso ya llegó, el socket aún no se ha cerrado
        await asyncio.gather(c.return_to_base(ROBOT_ID), c.pause(ROBOT_ID))
        await kick
        await asyncio.sleep(0.3)  # deja que _reconnect_loop haga su turno
        assert c.connected
        assert cloud.connections == 2
        assert cloud.logins["token"] == 2 and cloud.logins["password"] == 0
        open_ws = [w for w in cloud.sockets if not w.closed]
        assert len(open_ws) == 1
        await c.close()

    run(body)


def test_set_time_payload() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.set_time(ROBOT_ID, now=1_766_000_000.7, utc_offset=3600)

    cloud = run(body)
    cmds = [cmd for cmd in cloud.commands if cmd["control"] == "set_time"]
    assert cmds == [{"control": "set_time", "timezone": 3600, "time": 1_766_000_000}]


def test_history_image(monkeypatch: pytest.MonkeyPatch) -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        monkeypatch.setattr(const, "DEFAULT_HISTORY_IMAGE_URL", cloud.image_url)
        c = CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url)
        assert await c.get_history_file(ROBOT_ID, HISTORY_IMAGE) == history_file()
        # sweepImgUrl tal como llega de la nube: dirección de descarga con la ruta en name
        url = f"/sweeper-report/robot/nas/downLoad?name={HISTORY_IMAGE}"
        assert await c.get_history_file(ROBOT_ID, url) == history_file()
        assert cloud.image_requests == [HISTORY_IMAGE, HISTORY_IMAGE]
        # Solo imágenes del historial de ese robot: nada de rutas arbitrarias
        for bad in ("oss-sweeper-report/history/1/999/x.png", f"oss-sweeper-report/history/../{ROBOT_ID}/x.png",
                    f"other/{ROBOT_ID}/x.png", f"oss-sweeper-report/history/1/{ROBOT_ID}/x.png?a=b"):
            with pytest.raises(CongaError):
                await c.get_history_file(ROBOT_ID, bad)
        assert len(cloud.image_requests) == 2
        assert cloud.connections == 0  # no abre sesión con la nube

    run(body)


def test_history_image_error_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        monkeypatch.setattr(const, "DEFAULT_HISTORY_IMAGE_URL", cloud.url.replace("ws://", "http://") + "nada")
        c = CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url)
        with pytest.raises(CongaError, match="HTTP 404"):
            await c.get_history_file(ROBOT_ID, HISTORY_IMAGE)

    run(body)


def test_clean_all_without_map_starts_anyway() -> None:
    """Sin mapa no hay estancias: «limpiar todo» arranca con set_mode y el robot crea el mapa."""
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        cloud.send_empty_map = True
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.clean_all(ROBOT_ID)

    cloud = run(body)
    controls = [cmd["control"] for cmd in cloud.commands]
    assert "setRoomCleanPlan" not in controls
    start = [cmd for cmd in cloud.commands if cmd["control"] == "set_mode"]
    assert [(c["type"], c["value"]) for c in start] == [(0, 1)]


def test_clean_all_with_map_sends_every_room() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            await c.clean_all(ROBOT_ID)

    cloud = run(body)
    plan = [cmd for cmd in cloud.commands if cmd["control"] == "setRoomCleanPlan"][-1]
    assert [r["room_id"] for r in plan["order"]["roomPer"]] == [10, 11]
    assert not [cmd for cmd in cloud.commands if cmd["control"] == "set_mode"]
