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


def test_device_real_format() -> None:
    """Formato real de get_user_bind: versions y stats llegan como texto JSON."""
    import json

    d = Device.from_bind({"robotId": "5", "nickname": "Conga", "status": 1,
                          "versions": json.dumps([{"versionName": "S3.5.32"}]),
                          "stats": json.dumps({"clientType": "PHONE", "data": STATUS})})
    assert d.firmware == "S3.5.32"
    assert d.last_status is not None and d.last_status.battery == 100
