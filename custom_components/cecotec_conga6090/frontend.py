"""Tarjeta del mapa: la sirve la propia integración y le da los datos en JSON.

* ``/cecotec_conga6090/conga-map-card.js``: la tarjeta (se carga sola en el panel, sin añadir
  recursos a mano).
* ``GET /api/cecotec_conga6090/map/<vacuum entity_id>``: mapa, estancias, estado y
  programaciones de ese robot (hace falta haber iniciado sesión en Home Assistant).
* ``GET /api/cecotec_conga6090/history_image/<vacuum entity_id>?name=<image>``: PNG del mapa de
  una limpieza del historial (``image`` de ``get_history``). La nube manda el mapa de esa limpieza
  comprimido (no una imagen, aunque se llame ``.png``) y por HTTP sin cifrar: se dibuja aquí.
"""
from __future__ import annotations

import base64
import logging
import json
from pathlib import Path
from typing import Any
import zlib

from aiohttp import web
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conga6090 import CongaError, RobotMap
from .conga6090.mapdata import cell_room, history_image
from .const import DOMAIN, FAN_SPEEDS, WATER_OPTIONS
from .coordinator import CongaCoordinator
from .plans import DAY_NAMES, next_run

_LOGGER = logging.getLogger(__name__)

CARD_URL = f"/{DOMAIN}/conga-map-card.js"
CARD_FILE = Path(__file__).parent / "www" / "conga-map-card.js"


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Sirve la tarjeta y el endpoint del mapa (una vez, aunque haya varios robots)."""
    if hass.data.get(f"{DOMAIN}_frontend"):
        return
    hass.data[f"{DOMAIN}_frontend"] = True
    version = json.loads((Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))["version"]
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_FILE), cache_headers=False)])
    add_extra_js_url(hass, f"{CARD_URL}?v={version}")
    hass.http.register_view(CongaMapView())
    hass.http.register_view(CongaHistoryImageView())


def _coordinator(hass: HomeAssistant, entity_id: str) -> CongaCoordinator | str:
    """Coordinador del robot de esa entidad, o el motivo por el que no lo hay."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.platform != DOMAIN or entry.config_entry_id is None:
        return "Entidad desconocida"
    config_entry = hass.config_entries.async_get_entry(entry.config_entry_id)
    coordinator = getattr(config_entry, "runtime_data", None)
    if not isinstance(coordinator, CongaCoordinator):
        return "La integración no está cargada"
    return coordinator


class CongaMapView(HomeAssistantView):
    url = f"/api/{DOMAIN}/map/{{entity_id}}"
    name = f"api:{DOMAIN}:map"
    requires_auth = True

    async def get(self, request: web.Request, entity_id: str) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        registry = er.async_get(hass)
        coordinator = _coordinator(hass, entity_id)
        if isinstance(coordinator, str):
            return self.json_message(coordinator, 404 if coordinator.startswith("Entidad") else 503)
        payload = await hass.async_add_executor_job(card_payload, coordinator, _plan_switches(registry, coordinator))
        return self.json(payload)


class CongaHistoryImageView(HomeAssistantView):
    url = f"/api/{DOMAIN}/history_image/{{entity_id}}"
    name = f"api:{DOMAIN}:history_image"
    requires_auth = True

    async def get(self, request: web.Request, entity_id: str) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        coordinator = _coordinator(hass, entity_id)
        if isinstance(coordinator, str):
            return self.json_message(coordinator, 404 if coordinator.startswith("Entidad") else 503)
        name = request.query.get("name", "")
        if not coordinator.client.is_history_image(coordinator.robot_id, name):
            return self.json_message("Imagen no válida", 400)
        try:
            data = await coordinator.client.get_history_file(coordinator.robot_id, name)
            body, content_type = await hass.async_add_executor_job(history_image, data)
        except (CongaError, ValueError) as err:
            _LOGGER.warning("No se pudo sacar la imagen de una limpieza: %s", err)
            return self.json_message(str(err), 502)
        # Cada limpieza tiene su propia imagen y no cambia: el navegador puede guardarla.
        return web.Response(body=body, content_type=content_type,
                            headers={"Cache-Control": "private, max-age=2592000, immutable"})


def _plan_switches(registry: er.EntityRegistry, c: CongaCoordinator) -> dict[int, str]:
    out: dict[int, str] = {}
    for plan in c.data.plans or []:
        if entity_id := registry.async_get_entity_id("switch", DOMAIN, f"{c.robot_id}_plan_{plan.plan_id}"):
            out[plan.plan_id] = entity_id
    return out


def card_payload(c: CongaCoordinator, switches: dict[int, str]) -> dict[str, Any]:
    """Todo lo que dibuja la tarjeta. Coordenadas en metros del mapa (eje Y hacia arriba)."""
    data, client = c.data, c.client
    status = data.status
    out: dict[str, Any] = {
        "robot_id": c.robot_id,
        "cloud": {"connected": client.connected, "other_session": client.kicked,
                  "retry_in": round(client.retry_in)},
        "status": None,
        "map": None,
        "rooms": [{"id": r.room_id, "name": r.name} for r in data.rooms],
        "plans": [_plan(p, switches.get(p.plan_id)) for p in data.plans] if data.plans is not None else None,
        "next_plan": _next_plan(data.plans),
        "fan_speeds": list(FAN_SPEEDS),
        "water_options": WATER_OPTIONS,
        "days": DAY_NAMES,
    }
    if status is not None:
        out["status"] = {
            "state": status.state, "battery": status.battery, "charging": status.charging,
            "fault_code": status.fault_code, "problem": status.fault.is_problem,
            "fault": status.fault.key, "fault_kind": status.fault.kind,
            "clean_time_min": status.clean_time_min, "clean_area_m2": status.clean_area_m2,
            "cleaning_room_id": status.cleaning_room_id, "wind_power": status.wind_power,
            "water_level": status.water_level, "from_cloud_cache": data.status_from_server,
        }
    if data.map is not None:
        out["map"] = map_payload(data.map)
        out["map"]["updated"] = data.map_updated.isoformat() if data.map_updated else None
        names = {r.room_id: r.name for r in data.rooms}
        for room in out["map"]["rooms"]:
            room["name"] = names.get(room["id"], room["name"])
    return out


def _next_plan(plans: Any) -> dict[str, Any] | None:
    """Próxima limpieza programada (la misma que el sensor «Próximo plan»)."""
    found = next_run(plans, dt_util.now(), dt_util.get_default_time_zone())
    if found is None:
        return None
    when, plan = found
    return {"at": when.isoformat(), "id": plan.plan_id, "name": plan.name}


def _plan(p: Any, switch: str | None) -> dict[str, Any]:
    return {
        "id": p.plan_id, "name": p.name, "enabled": p.enabled, "repeat": p.repeat, "time": p.time,
        "weekdays": sorted(p.weekdays), "switch": switch,
        "rooms": [{"id": r.room_id, "name": r.name, "wind_power": r.wind_power,
                   "water_level": r.water_level, "twice_clean": r.twice_clean,
                   "clean_mode": r.clean_mode, "carpet_boost": r.carpet_boost} for r in p.rooms],
    }


def map_payload(m: RobotMap) -> dict[str, Any]:
    """Rejilla recortada a lo que tiene datos, comprimida (zlib) y en base64.

    Fila ``j`` de ``grid`` = celda ``y0 + j`` (de abajo arriba), columna ``i`` = celda ``x0 + i``.
    Valores: 0 desconocido, 1 suelo, 255 pared, 10–49 estancia, 60–99 estancia ya limpiada.
    """
    w, h, grid = m.width, m.height, m.grid
    rows = [y for y in range(h) if grid[y * w:(y + 1) * w].strip(b"\0")]
    if rows:
        x0 = min(w - len(grid[y * w:(y + 1) * w].lstrip(b"\0")) for y in rows)
        x1 = max(len(grid[y * w:(y + 1) * w].rstrip(b"\0")) for y in rows)
        y0, y1 = rows[0], rows[-1] + 1
    else:
        x0 = y0 = 0
        x1, y1 = w, h
    cropped = b"".join(grid[y * w + x0:y * w + x1] for y in range(y0, y1))
    head = m.head
    rooms = []
    present = {cell_room(v) for v in set(cropped)} - {None}
    for r in m.rooms:
        rooms.append({"id": r.room_id, "name": r.name, "x": r.label_x, "y": r.label_y,
                      "on_map": r.room_id in present})

    def pose(p: Any) -> dict[str, float] | None:
        return {"x": p.x, "y": p.y, "phi": p.phi} if p is not None else None

    def areas(key: str) -> list[dict[str, Any]]:
        return [{"type": a.get("type", 0), "points": [[pt.get("x", 0.0), pt.get("y", 0.0)] for pt in a.get("points", [])]}
                for a in m.data.get(key, [])]

    return {
        "map_id": m.map_id,
        "resolution": head.get("resolution", 0.05) or 0.05,
        "min_x": head.get("minX", 0.0), "min_y": head.get("minY", 0.0),
        "x0": x0, "y0": y0, "width": x1 - x0, "height": y1 - y0,
        "grid": base64.b64encode(zlib.compress(cropped, 6)).decode(),
        "rooms": rooms,
        "neighbours": {str(k): sorted(v) for k, v in m.room_neighbours().items()},
        "charger": pose(m.charger),
        "robot": pose(m.robot),
        "path": [[round(x, 3), round(y, 3)] for x, y in m.path],
        "virtual_walls": areas("virtualWalls"),
        "areas": areas("areasInfo"),
    }
