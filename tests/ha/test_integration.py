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
    assert len(events[calendar]["events"]) == 3  # lunes, miércoles y viernes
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
    await cloud.push_status(workMode=1, chargeStatus=0, battary=80)
    for _ in range(50):
        await hass.async_block_till_done()
        if hass.states.get(vacuum).state == "cleaning":
            break
        await asyncio.sleep(0.02)
    assert hass.states.get(vacuum).state == "cleaning"
    assert hass.states.get(_entity(hass, "sensor", "battery")).state == "80"

    await cloud.push_status(faultCode=500)
    for _ in range(50):
        await hass.async_block_till_done()
        if hass.states.get(problem).state == "on":
            break
        await asyncio.sleep(0.02)
    assert hass.states.get(problem).state == "on"
    assert hass.states.get(problem).attributes["codigo"] == 500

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
