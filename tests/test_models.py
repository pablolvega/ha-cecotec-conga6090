from __future__ import annotations

import pytest

from conga6090.models import CleaningRecord, Device, RobotStatus
from tests.fakes import ROBOT_ID, STATUS


@pytest.mark.parametrize(
    ("work_mode", "charge", "state"),
    [(0, 1, "docked"), (0, 0, "idle"), (1, 0, "cleaning"), (10, 0, "cleaning"),
     (4, 0, "paused"), (5, 0, "returning"), (77, 0, "unknown"),
     # zona: 35 guardada, 30 limpiando, 31 pausa, 32 volviendo, 33 fallo
     (35, 1, "docked"), (35, 0, "idle"), (30, 1, "cleaning"), (30, 0, "cleaning"),
     (31, 0, "paused"), (32, 0, "returning"), (33, 0, "error"), (25, 0, "cleaning")],
)
def test_state(work_mode: int, charge: int, state: str) -> None:
    st = RobotStatus.from_push({**STATUS, "workMode": work_mode, "chargeStatus": charge})
    assert st.state == state


def test_status_fields() -> None:
    st = RobotStatus.from_push({**STATUS, "battary": 200, "cleanSize": 48, "cleaning_roomId": 14})
    assert st.robot_id == ROBOT_ID
    assert st.battery == 100  # 200 = llena, se recorta como la app
    assert st.clean_area_m2 == pytest.approx(0.48)
    assert st.cleaning_room_id == 14
    assert st.map_id == 99
    assert RobotStatus.from_push({**STATUS, "battary": 57}).battery == 57


def test_device() -> None:
    d = Device.from_bind({"robotId": "5", "nickname": "", "status": 1, "versions": [{"versionName": "S3"}],
                          "stats": {"data": STATUS}})
    assert (d.robot_id, d.name, d.firmware, d.online) == (5, "Conga 6090", "S3", True)
    assert d.last_status is not None and d.last_status.state == "docked"


def test_history_record() -> None:
    r = CleaningRecord.from_api({"beginTime": 1_700_000_000, "endTime": 1_700_003_000, "cleanTime": 50,
                                 "totalArea": 2880, "taskStatus": 1, "sweepImgUrl": "a.png"})
    assert r.area_m2 == pytest.approx(28.8)
    assert (r.end - r.begin).total_seconds() == 3000
    assert (r.wind_power, r.water_level, r.clean_type, r.map_name) == (None, None, None, "")


def test_history_record_details() -> None:
    r = CleaningRecord.from_api({"id": "9", "beginTime": 1_797_496_049, "endTime": 1_797_500_842, "cleanTime": 57,
                                 "totalArea": 2880, "taskStatus": 1, "cleanType": 52, "cleanPerfer": 2,
                                 "waterCtrl": 10, "sweepOrMopping": 0, "mapName": "Casa", "roomName": "",
                                 "sweepImgUrl": "/sweeper-report/robot/nas/downLoad?name=oss-sweeper-report/history/x.png"})
    assert (r.record_id, r.wind_power, r.water_level, r.clean_type, r.mopping) == ("9", 2, 10, 52, 0)
    assert (r.map_name, r.room_name, r.image_path) == ("Casa", "", "oss-sweeper-report/history/x.png")


def test_device_real_format() -> None:
    """Formato real de get_user_bind: versions y stats llegan como texto JSON."""
    import json

    d = Device.from_bind({"robotId": "5", "nickname": "Conga", "status": 1,
                          "versions": json.dumps([{"versionName": "S3.5.32"}]),
                          "stats": json.dumps({"clientType": "PHONE", "data": STATUS})})
    assert d.firmware == "S3.5.32"
    assert d.last_status is not None and d.last_status.battery == 100


@pytest.mark.parametrize(
    ("code", "fault_type", "kind", "key", "problem"),
    [(0, 0, "none", None, False),
     (2105, 3, "status", "charged", False),
     (2103, 3, "status", "charging", False),  # cargando: no es un problema
     (2102, 3, "status", "returning_finished", False),
     (519, 1, "fault", "main_brush_stuck", True),
     (527, 1, "fault", "dust_bin_full", True),
     (2000, 2, "warning", "dust_bin_full", True),
     (2003, 2, "warning", "battery_too_low_for_schedule", True),
     (150, 0, "error", "internal_error", True),  # 100–200: fallo interno
     (599, 1, "fault", "unknown_fault", True),  # sin tabla: se avisa igualmente
     (2199, 3, "status", None, False),
     (9999, None, "fault", "unknown_fault", True),
     (150, 3, "error", "internal_error", True),  # type viejo: manda el rango
     (9998, 3, "status", None, False)],
)
def test_fault_codes(code: int, fault_type: int | None, kind: str, key: str | None, problem: bool) -> None:
    push = {**STATUS, "faultCode": code}
    if fault_type is None:
        push.pop("type")
    else:
        push["type"] = fault_type
    fault = RobotStatus.from_push(push).fault
    assert (fault.code, fault.kind, fault.key, fault.is_problem) == (code, kind, key, problem)


def test_fault_keys_are_unique_and_known() -> None:
    from conga6090 import NORMAL_FAULT_CODES, PROBLEM_KEYS, STATUS_KEYS

    assert len(PROBLEM_KEYS) == len(set(PROBLEM_KEYS)) and "internal_error" in PROBLEM_KEYS
    assert "charging" in STATUS_KEYS and not set(PROBLEM_KEYS) & {"charging", "charged"}
    assert {0, 2103, 2105, 2110} <= NORMAL_FAULT_CODES and 519 not in NORMAL_FAULT_CODES


def test_fault_keys_have_translations() -> None:
    import json
    from pathlib import Path

    from conga6090 import PROBLEM_KEYS, STATUS_KEYS

    base = Path(__file__).parent.parent / "custom_components" / "cecotec_conga6090"
    for name in ("strings.json", "translations/en.json", "translations/es.json"):
        sensors = json.loads((base / name).read_text(encoding="utf-8"))["entity"]["sensor"]
        assert set(sensors["error"]["state"]) == {"none", *PROBLEM_KEYS}, name
        assert set(sensors["message"]["state"]) == {"none", *STATUS_KEYS}, name
