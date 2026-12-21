"""Pruebas de la integración en un Home Assistant de pruebas, contra la nube simulada."""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.cecotec_conga6090.conga6090 import const as lib_const
from custom_components.cecotec_conga6090.const import DOMAIN
from tests.fakes import PASSWORD, ROBOT_ID, USERNAME, FakeCloud


@pytest.fixture
async def cloud(socket_enabled):  # noqa: ANN001
    fake = FakeCloud()
    await fake.start()
    with patch.object(lib_const, "DEFAULT_WS_URL", fake.url):
        yield fake
    await fake.stop()


async def _setup(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result["result"].entry_id


def _entity(hass: HomeAssistant, domain: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{ROBOT_ID}_{key}")
    assert entity_id, f"{domain} {key}"
    return entity_id


async def test_bad_password(hass: HomeAssistant, enable_custom_integrations, cloud: FakeCloud) -> None:  # noqa: ANN001
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: "mala"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_full_flow(hass: HomeAssistant, enable_custom_integrations, cloud: FakeCloud,  # noqa: ANN001
                         hass_storage) -> None:  # noqa: ANN001
    entry_id = await _setup(hass)
    entry = hass.config_entries.async_get_entry(entry_id)
    assert entry.unique_id == str(ROBOT_ID)
    assert entry.data["token"] and entry.data["user_id"]

    vacuum = _entity(hass, "vacuum", "vacuum")
    assert hass.states.get(vacuum).state == "docked"
    assert hass.states.get(_entity(hass, "sensor", "battery")).state == "100"
    assert hass.states.get(_entity(hass, "sensor", "state")).state == "docked"
    image = _entity(hass, "image", "map")
    assert hass.states.get(image).state not in ("unavailable", "unknown")

    # Programaciones (solo lectura) y aviso de fallo
    plans = hass.states.get(_entity(hass, "sensor", "plans"))
    assert plans.state == "1"
    assert [p["nombre"] for p in plans.attributes["planes"]] == ["Mañanas", "Apagado"]
    assert plans.attributes["planes"][0]["hora"] == "09:15"
    assert hass.states.get(_entity(hass, "sensor", "next_plan")).state not in ("unavailable", "unknown")
    calendar = _entity(hass, "calendar", "plans_calendar")
    assert hass.states.get(calendar).state in ("on", "off")
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    now = dt_util.now()
    events = await hass.services.async_call(
        "calendar", "get_events", {"entity_id": calendar, "start_date_time": now.isoformat(),
                                   "end_date_time": (now + timedelta(days=7)).isoformat()},
        blocking=True, return_response=True)
    assert len(events[calendar]["events"]) == 3  # lunes, miércoles y viernes (weekday 0b0101010)
    assert events[calendar]["events"][0]["summary"] == "Mañanas: Salón"
    problem = _entity(hass, "binary_sensor", "problem")
    assert hass.states.get(problem).state == "off"
    salon = _entity(hass, "button", "clean_room_10")
    _entity(hass, "button", "clean_room_11")

    # Botón de estancia -> setRoomCleanPlan solo con esa estancia
    await hass.services.async_call("button", "press", {"entity_id": salon}, blocking=True)
    plan = [c for c in cloud.commands if c["control"] == "setRoomCleanPlan"][-1]
    assert [r["room_id"] for r in plan["order"]["roomPer"]] == [10]

    # Acciones del aspirador
    for service in ("pause", "return_to_base"):
        await hass.services.async_call("vacuum", service, {"entity_id": vacuum}, blocking=True)
    modes = [(c["type"], c["value"]) for c in cloud.commands if c["control"] == "set_mode"]
    assert modes == [(0, 2), (3, 1)]
    await hass.services.async_call("vacuum", "send_command", {
        "entity_id": vacuum, "command": "clean_rooms", "params": {"rooms": ["cocina"]}}, blocking=True)
    plan = [c for c in cloud.commands if c["control"] == "setRoomCleanPlan"][-1]
    assert [r["room_id"] for r in plan["order"]["roomPer"]] == [11]

    # Estancias como zonas para las áreas de HA (CLEAN_AREA)
    entity = hass.data["entity_components"]["vacuum"].get_entity(vacuum)
    segments = await entity.async_get_segments()
    assert [(s.id, s.name) for s in segments] == [("10", "Salón"), ("11", "Cocina")]
    await entity.async_clean_segments(["11", "10"])
    plan = [c for c in cloud.commands if c["control"] == "setRoomCleanPlan"][-1]
    assert [r["room_id"] for r in plan["order"]["roomPer"]] == [11, 10]

    # Push del robot -> estado al momento, sin consultar
    # (La orden anterior ya deja el robot simulado limpiando: se espera a que llegue este push.)
    battery = _entity(hass, "sensor", "battery")
    await cloud.push_status(workMode=1, chargeStatus=0, battary=80)
    for _ in range(50):
        await hass.async_block_till_done()
        if hass.states.get(battery).state == "80":
            break
        await asyncio.sleep(0.02)
    assert hass.states.get(vacuum).state == "cleaning"
    assert hass.states.get(battery).state == "80"

    # Limpiando una zona el robot no manda el mapa: si lleva un rato sin llegar, se pide
    from dataclasses import replace

    from homeassistant.util import dt as dt_util

    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    coordinator.data = replace(coordinator.data, map_updated=dt_util.utcnow() - timedelta(minutes=1))
    asked = sum(c["control"] == "get_map" for c in cloud.commands)
    await cloud.push_status(workMode=30, chargeStatus=0)
    for _ in range(100):
        await hass.async_block_till_done()
        if sum(c["control"] == "get_map" for c in cloud.commands) > asked:
            break
        await asyncio.sleep(0.02)
    assert sum(c["control"] == "get_map" for c in cloud.commands) == asked + 1

    await cloud.push_status(faultCode=500)
    for _ in range(50):
        await hass.async_block_till_done()
        if hass.states.get(problem).state == "on":
            break
        await asyncio.sleep(0.02)
    assert hass.states.get(problem).state == "on"
    assert hass.states.get(problem).attributes["codigo"] == 500
    assert hass.states.get(_entity(hass, "sensor", "error")).state == "lidar_blocked"

    # Cargando (2103) es un mensaje de estado, no un problema
    await cloud.push_status(faultCode=2103, type=3)
    for _ in range(50):
        await hass.async_block_till_done()
        if hass.states.get(problem).state == "off":
            break
        await asyncio.sleep(0.02)
    assert hass.states.get(problem).state == "off"
    assert hass.states.get(_entity(hass, "sensor", "error")).state == "none"
    assert hass.states.get(_entity(hass, "sensor", "message")).state == "charging"

    # Mapa en PNG
    from homeassistant.components.image import async_get_image

    img = await async_get_image(hass, image)
    assert img.content[:8] == b"\x89PNG\r\n\x1a\n"
    _check_card_attributes(hass.states.get(image).attributes, img.content)

    # Al descargar se guarda la caché; al recargar con el robot mandando mapas vacíos,
    # el mapa y los botones de estancias siguen ahí.
    assert await hass.config_entries.async_unload(entry_id)
    await hass.async_block_till_done()
    stored = hass_storage[f"{DOMAIN}.{entry_id}"]["data"]
    assert [r[0] for r in stored["rooms"]] == [10, 11] and stored["map"]

    cloud.send_empty_map = True
    assert await hass.config_entries.async_setup(entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(image).state not in ("unavailable", "unknown")
    assert hass.states.get(salon).state != "unavailable"
    # La reconexión usó el token guardado, no la contraseña
    assert cloud.logins["token"] >= 1
    assert await hass.config_entries.async_unload(entry_id)
    await hass.async_block_till_done()


def _check_card_attributes(attrs, png: bytes) -> None:  # noqa: ANN001
    """La calibración lleva un punto del mundo (mm) al píxel correcto del PNG servido."""
    import io

    from PIL import Image

    points = attrs["calibration_points"]
    assert len(points) == 3
    (a, b, c) = points
    ax, ay = a["vacuum"]["x"], a["vacuum"]["y"]
    ux, uy = b["vacuum"]["x"] - ax, b["vacuum"]["y"] - ay
    vx, vy = c["vacuum"]["x"] - ax, c["vacuum"]["y"] - ay
    det = ux * vy - uy * vx

    def to_px(x: float, y: float) -> tuple[float, float]:
        s = ((x - ax) * vy - (y - ay) * vx) / det
        t = (ux * (y - ay) - uy * (x - ax)) / det
        return tuple(a["map"][k] + s * (b["map"][k] - a["map"][k]) + t * (c["map"][k] - a["map"][k])
                     for k in ("x", "y"))

    img = Image.open(io.BytesIO(png)).convert("RGBA")
    assert (b["map"]["x"], c["map"]["y"]) == img.size
    # Pared exterior del mapa simulado: celda (5, 20) -> (-0,725 m, 0,025 m); suelo en (10, 20)
    wall = img.getpixel(tuple(int(v) for v in to_px(-725, 25)))
    floor = img.getpixel(tuple(int(v) for v in to_px(-475, 25)))
    assert wall[:3] == (60, 64, 72) and floor[:3] != (60, 64, 72) and floor[3] == 255
    # Una celda fuera de la casa es transparente
    assert img.getpixel(tuple(int(v) for v in to_px(-775, 25)))[3] == 0

    rooms = attrs["rooms"]
    assert {k: r["name"] for k, r in rooms.items()} == {"10": "Salón", "11": "Cocina"}
    assert len(rooms["10"]["outline"]) == 4 and (rooms["10"]["x"], rooms["10"]["y"]) == (-400, 0)


async def test_plans_and_room_names(hass: HomeAssistant, enable_custom_integrations,  # noqa: ANN001
                                    cloud: FakeCloud) -> None:
    await _setup(hass)
    vacuum = _entity(hass, "vacuum", "vacuum")

    # Interruptor por programación
    manana = _entity(hass, "switch", "plan_5001")
    apagado = _entity(hass, "switch", "plan_5002")
    assert hass.states.get(manana).state == "on" and hass.states.get(apagado).state == "off"
    assert hass.states.get(manana).attributes["dias"] == ["lunes", "miércoles", "viernes"]
    await hass.services.async_call("switch", "turn_off", {"entity_id": manana}, blocking=True)
    sent = [c for c in cloud.commands if c["control"] == "setOrder6090"][-1]["order"]
    assert sent["orderid"] == 5001 and sent["enable"] == 0
    assert hass.states.get(manana).state == "off"

    # Crear una programación desde HA: martes y jueves a las 21:30 en la cocina
    await hass.services.async_call(DOMAIN, "save_plan", {
        "entity_id": vacuum, "name": "Noches", "time": "21:30:00", "days": ["tuesday", "thursday"],
        "rooms": ["Cocina"], "water_level": "0"}, blocking=True)
    sent = [c for c in cloud.commands if c["control"] == "setOrder6090"][-1]["order"]
    assert (sent["weekday"], sent["day_time"], sent["order_name"]) == (20, 1290, "Noches")
    assert [(r["room_id"], r["waterlevel"]) for r in sent["roomPer"]] == [(11, 0)]
    await hass.async_block_till_done()
    new_switch = _entity(hass, "switch", f"plan_{sent['orderid']}")
    assert hass.states.get(new_switch).state == "on"
    assert hass.states.get(_entity(hass, "sensor", "plans")).state == "1"  # Mañanas quedó apagada

    # Cambiarla (mismo id) y borrarla
    await hass.services.async_call(DOMAIN, "save_plan", {
        "entity_id": vacuum, "plan": "Noches", "name": "Noches", "time": "22:00", "days": ["friday"]},
        blocking=True)
    edited = [c for c in cloud.commands if c["control"] == "setOrder6090"][-1]["order"]
    assert edited["orderid"] == sent["orderid"] and edited["weekday"] == 1 << 5
    assert [r["room_id"] for r in edited["roomPer"]] == [10, 11]  # sin estancias = toda la casa
    await hass.services.async_call(DOMAIN, "delete_plan", {"entity_id": vacuum, "plan": "Noches"},
                                   blocking=True)
    assert cloud.commands[-2] == {"control": "deleteOrder6090", "orderid": sent["orderid"]}
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{ROBOT_ID}_plan_{sent['orderid']}") is None

    from homeassistant.exceptions import ServiceValidationError

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "delete_plan", {"entity_id": vacuum, "plan": "No existe"},
                                       blocking=True)

    # Cambiar el nombre de una estancia: campo de texto y acción
    cocina = _entity(hass, "text", "room_name_11")
    assert hass.states.get(cocina).state == "Cocina"
    await hass.services.async_call("text", "set_value", {"entity_id": cocina, "value": "Office"}, blocking=True)
    sent = [c for c in cloud.commands if c["control"] == "setPlanData6090"][-1]
    assert [(r["roomID"], r["roomName"]) for r in sent["roomInfo"]] == [(10, "Salón"), (11, "Office")]
    assert hass.states.get(cocina).state == "Office"
    assert hass.states.get(vacuum).attributes["rooms"][11] == "Office"
    await hass.services.async_call(DOMAIN, "rename_room", {"entity_id": vacuum, "room": "salón", "name": "Comedor"},
                                   blocking=True)
    assert hass.states.get(_entity(hass, "text", "room_name_10")).state == "Comedor"


async def test_clock_sync_on_start_and_dst_change(hass: HomeAssistant, enable_custom_integrations,  # noqa: ANN001
                                                  cloud: FakeCloud) -> None:
    await hass.config.async_update(time_zone="Europe/Madrid")
    entry_id = await _setup(hass)
    coordinator = hass.config_entries.async_get_entry(entry_id).runtime_data

    def synced() -> list[dict]:
        return [c for c in cloud.commands if c["control"] == "set_time"]

    first = synced()
    assert len(first) == 1 and first[0]["timezone"] in (3600, 7200)

    # Sin cambio de hora, la consulta periódica no vuelve a mandarlo.
    await coordinator.async_refresh()
    assert len(synced()) == 1

    # Cambio de hora (otra diferencia con UTC): se vuelve a poner en hora en la siguiente consulta.
    coordinator.client._status_at.clear()  # noqa: SLF001
    with patch.object(type(coordinator), "_utc_offset", staticmethod(lambda: 10800)):
        await coordinator.async_refresh()
    assert synced()[-1]["timezone"] == 10800

    # El botón lo manda cuando se pulsa.
    await hass.services.async_call("button", "press", {"entity_id": _entity(hass, "button", "sync_time")},
                                   blocking=True)
    assert len(synced()) == 3


async def test_history_details_and_image(hass: HomeAssistant, enable_custom_integrations, cloud: FakeCloud,  # noqa: ANN001
                                         hass_client) -> None:  # noqa: ANN001
    from tests.fakes import HISTORY_IMAGE

    await _setup(hass)
    vacuum = _entity(hass, "vacuum", "vacuum")
    res = await hass.services.async_call(DOMAIN, "get_history", {"entity_id": vacuum}, blocking=True,
                                         return_response=True)
    rec = res[vacuum]["records"][0]
    assert rec["duration_min"] == 50 and rec["area_m2"] == 28.8
    assert (rec["fan_speed"], rec["water"], rec["map_name"], rec["image"]) == ("turbo", "medium", "Casa", HISTORY_IMAGE)

    client = await hass_client()
    with patch.object(lib_const, "DEFAULT_HISTORY_IMAGE_URL", cloud.image_url):
        resp = await client.get(f"/api/{DOMAIN}/history_image/{vacuum}", params={"name": HISTORY_IMAGE})
        assert resp.status == 200 and resp.content_type == "image/png"
        png = await resp.read()
        assert png.startswith(b"\x89PNG")
        # Nada de rutas que no sean del historial de este robot
        resp = await client.get(f"/api/{DOMAIN}/history_image/{vacuum}", params={"name": "../../etc/passwd"})
        assert resp.status == 400
        resp = await client.get(f"/api/{DOMAIN}/history_image/vacuum.otro", params={"name": HISTORY_IMAGE})
        assert resp.status == 404
    assert cloud.image_requests == [HISTORY_IMAGE]


async def test_card_next_plan_and_stop(hass: HomeAssistant, enable_custom_integrations, cloud: FakeCloud,  # noqa: ANN001
                                       hass_client) -> None:  # noqa: ANN001
    await _setup(hass)
    vacuum = _entity(hass, "vacuum", "vacuum")
    client = await hass_client()
    resp = await client.get(f"/api/{DOMAIN}/map/{vacuum}")
    assert resp.status == 200
    data = await resp.json()
    # «Mañanas» (activa, 9:15) es la próxima; «Apagado» está desactivada
    assert data["next_plan"]["name"] == "Mañanas" and data["next_plan"]["at"][11:16] == "09:15"

    await hass.services.async_call("vacuum", "stop", {"entity_id": vacuum}, blocking=True)
    modes = [(c["type"], c["value"]) for c in cloud.commands if c["control"] == "set_mode"]
    assert modes[-1] == (0, 0)
