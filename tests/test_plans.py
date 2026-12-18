"""Programaciones del robot: lectura de getOrder6090 y cálculo de fechas."""
from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp

import pytest

from conga6090 import CleaningPlan, CongaClient, CongaError, weekday_mask
from conga6090.models import NORMAL_FAULT_CODES
from tests.fakes import PASSWORD, ROBOT_ID, USERNAME, FakeCloud
from tests.test_client import run

# plans.py no depende de Home Assistant: se carga suelto para probarlo aquí también.
def _plans_module():
    import types

    pkg = types.ModuleType("conga_pkg")
    pkg.__path__ = []
    sys.modules.setdefault("conga_pkg", pkg)
    sys.modules["conga_pkg.conga6090"] = sys.modules["conga6090"]
    spec = importlib.util.spec_from_file_location(
        "conga_pkg.plans", Path(__file__).resolve().parent.parent / "custom_components/cecotec_conga6090/plans.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ORDER = {"orderid": 7, "order_name": "Plan", "enable": 1, "repeat": 1, "weekday": 0b0101010,
         "day_time": 555, "roomPer": [{"room_id": 10, "room_name": "Salón", "windpower": 2,
                                       "waterlevel": 10, "twiceclean": 1}]}


def test_plan_from_order() -> None:
    p = CleaningPlan.from_order(ORDER)
    assert (p.plan_id, p.name, p.enabled, p.repeat, p.time) == (7, "Plan", True, True, "09:15")
    assert p.weekdays == [0, 2, 4]  # lunes, miércoles, viernes (bit 0 = domingo)
    assert p.rooms[0].name == "Salón" and p.rooms[0].twice_clean


def test_occurrences_and_next_run() -> None:
    plans = _plans_module()
    tz = timezone(timedelta(hours=1))
    p = CleaningPlan.from_order(ORDER)
    monday = datetime(2026, 12, 14, 0, 0, tzinfo=tz)
    runs = list(plans.occurrences(p, monday, monday + timedelta(days=7), tz))
    assert [r.strftime("%a %H:%M") for r in runs] == ["Mon 09:15", "Wed 09:15", "Fri 09:15"]
    # pasada la hora del lunes, el siguiente es el miércoles
    when, plan = plans.next_run([p], monday.replace(hour=10), tz)
    assert when == datetime(2026, 12, 16, 9, 15, tzinfo=tz) and plan is p
    off = CleaningPlan.from_order({**ORDER, "enable": 0})
    assert plans.next_run([off], monday, tz) is None
    once = CleaningPlan.from_order({**ORDER, "repeat": 0})
    assert len(list(plans.occurrences(once, monday, monday + timedelta(days=14), tz))) == 1
    info = plans.describe(p)
    assert info["dias"] == ["lunes", "miércoles", "viernes"] and info["estancias"] == ["Salón"]


def test_normal_fault_codes() -> None:
    assert 2105 in NORMAL_FAULT_CODES and 0 in NORMAL_FAULT_CODES and 500 not in NORMAL_FAULT_CODES


def test_client_get_plans() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            plans = await c.get_plans(ROBOT_ID)
            assert [(p.name, p.enabled) for p in plans] == [("Mañanas", True), ("Apagado", False)]
            assert c.plans[ROBOT_ID] == plans

    run(body)


def test_weekday_bits_match_the_app() -> None:
    # Plan real de martes y jueves: weekday = 20 (bits 2 y 4); bit 0 = domingo.
    assert CleaningPlan.from_order({**ORDER, "weekday": 20}).weekdays == [1, 3]
    assert weekday_mask([1, 3]) == 20 and weekday_mask([6]) == 1 and weekday_mask(range(7)) == 127
    with pytest.raises(ValueError):
        weekday_mask([7])


def test_client_create_toggle_and_delete_plan() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            plans = await c.save_plan(ROBOT_ID, name="Noches", minute_of_day=21 * 60 + 30, days=[1, 3],
                                      room_ids=[11], wind_power=3, twice_clean=False)
            sent = [d for d in cloud.commands if d["control"] == "setOrder6090"][-1]["order"]
            assert sent["weekday"] == 20 and sent["day_time"] == 1290 and sent["mapid"] == 99
            assert sent["enable"] == 1 and sent["repeat"] == 1 and sent["order_name"] == "Noches"
            assert [(r["room_id"], r["windpower"], r["twiceclean"]) for r in sent["roomPer"]] == [(11, 3, 0)]
            assert set(sent) == {"arealist", "day_time", "enable", "mapid", "order_name", "orderid",
                                 "repeat", "roomPer", "virwallList", "weekday"}
            new = next(p for p in plans if p.name == "Noches")
            assert new.weekdays == [1, 3] and new.time == "21:30"

            plans = await c.set_plan_enabled(ROBOT_ID, 5001, False)
            assert not next(p for p in plans if p.plan_id == 5001).enabled
            toggled = [d for d in cloud.commands if d["control"] == "setOrder6090"][-1]["order"]
            assert toggled["orderid"] == 5001 and toggled["roomPer"][0]["room_name"] == "Salón"

            plans = await c.delete_plan(ROBOT_ID, 5002)
            assert 5002 not in [p.plan_id for p in plans]
            assert cloud.commands[-2] == {"control": "deleteOrder6090", "orderid": 5002}
            with pytest.raises(CongaError):
                await c.delete_plan(ROBOT_ID, 1234)
            with pytest.raises(CongaError):
                await c.save_plan(ROBOT_ID, name="x", minute_of_day=60, days=[], room_ids=[10])
            with pytest.raises(CongaError):
                await c.save_plan(ROBOT_ID, name="x", minute_of_day=60, days=[0], room_ids=[42])

    run(body)


def test_client_rename_room() -> None:
    async def body(cloud: FakeCloud, http: aiohttp.ClientSession) -> None:
        async with CongaClient(http, USERNAME, PASSWORD, ws_url=cloud.url) as c:
            m = await c.rename_room(ROBOT_ID, 11, "  Cocina nueva ")
            sent = [d for d in cloud.commands if d["control"] == "setPlanData6090"][-1]
            assert sent["mapid"] == 99 and sent["mapName"] == "Casa" and sent["virwallList"] == []
            assert [(r["roomID"], r["roomName"]) for r in sent["roomInfo"]] == [(10, "Salón"), (11, "Cocina nueva")]
            assert {r.room_id: r.name for r in m.rooms} == {10: "Salón", 11: "Cocina nueva"}
            with pytest.raises(CongaError):
                await c.rename_room(ROBOT_ID, 11, "  ")
            with pytest.raises(CongaError):
                await c.rename_room(ROBOT_ID, 42, "Baño")
            # Con paredes virtuales no se toca nada: reenviarlas no está verificado.
            cloud.map_walls = True
            sent_before = len([d for d in cloud.commands if d["control"] == "setPlanData6090"])
            with pytest.raises(CongaError, match="paredes"):
                await c.rename_room(ROBOT_ID, 10, "Comedor")
            assert len([d for d in cloud.commands if d["control"] == "setPlanData6090"]) == sent_before

    run(body)


def test_room_settings_override_general_ones() -> None:
    from conga6090.client import apply_room_settings

    prefs = {10: {"windpower": 2, "waterlevel": 10, "twiceclean": 0, "carpet": 1}}
    out = apply_room_settings(prefs, {12: {"wind_power": 3, "water_level": 13, "twice_clean": True}},
                              [10, 12, 13], wind_power=1)
    assert out[10] == {"windpower": 1, "waterlevel": 10, "twiceclean": 0, "carpet": 1}
    assert out[12] == {"windpower": 3, "waterlevel": 13, "twiceclean": 1}
    assert out[13] == {"windpower": 1}
    assert prefs[10]["windpower"] == 2  # no toca el original


def test_plan_order_room_mode_carpet_and_sweep_mode() -> None:
    from conga6090.client import apply_room_settings, build_plan_order
    from conga6090.mapdata import Room

    rooms = [Room(10, "A"), Room(12, "B")]
    prefs = apply_room_settings({}, {10: {"clean_mode": 1, "carpet_boost": True, "water_level": 12}}, [10, 12])
    order = build_plan_order(rooms, prefs, name="P", minute_of_day=60, weekday=2, map_id=1, plan_id=5)
    a, b = order["roomPer"]
    assert (a["cleanmode"], a["carpet"], a["waterlevel"], a["sweep_mode"]) == (1, 1, 12, 3)
    assert (b["cleanmode"], b["carpet"], b["sweep_mode"]) == (0, 0, 1)
    plan = CleaningPlan.from_order({**order, "roomPer": [{**a, "room_name": "A"}]})
    assert plan.rooms[0].clean_mode == 1 and plan.rooms[0].carpet_boost
