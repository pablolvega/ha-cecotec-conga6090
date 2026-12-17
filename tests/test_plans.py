"""Programaciones del robot: lectura de getOrder6090 y cálculo de fechas."""
from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp

from conga6090 import CleaningPlan, CongaClient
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


ORDER = {"orderid": 7, "order_name": "Plan", "enable": 1, "repeat": 1, "weekday": 0b0010101,
         "day_time": 555, "roomPer": [{"room_id": 10, "room_name": "Salón", "windpower": 2,
                                       "waterlevel": 10, "twiceclean": 1}]}


def test_plan_from_order() -> None:
    p = CleaningPlan.from_order(ORDER)
    assert (p.plan_id, p.name, p.enabled, p.repeat, p.time) == (7, "Plan", True, True, "09:15")
    assert p.weekdays == [0, 2, 4]  # lunes, miércoles, viernes con bit 0 = lunes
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
