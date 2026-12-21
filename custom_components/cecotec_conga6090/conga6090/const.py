"""Constantes del protocolo (ver API.md)."""
from __future__ import annotations

DISCOVERY_URL = "https://cecotec-ota.3irobotix.net:8001/service-publish/open/upgrade/try_upgrade"
DEFAULT_WS_URL = "wss://tcp-cecotec.3irobotix.net:9090"
DEFAULT_HISTORY_IMAGE_URL = "http://web-eu.3irobotix.net:8006/sweeper-report/robot/nas/downLoad"
HISTORY_IMAGE_PREFIX = "oss-sweeper-report/history/"

# Identidad de la app oficial 1.8.0
FACTORY_ID = 1003
APP_VERSION_CODE = 10800
APP_VERSION_NAME = "1.8.0"
PROJECT_TYPE = "android-es.cecotec.s6090"
DEFAULT_LANG = "es"

# Servicios
SVC_LOGIN = "sweeper-app-user/auth/login"
SVC_LOGIN_TOKEN = "sweeper-app-user/auth/login_token"
SVC_LOGOUT = "sweeper-app-user/auth/logout"
SVC_USER_BIND = "sweeper-robot-center/app/get_user_bind"
SVC_TO_BIND = "sweeper-transmit/transmit/to_bind"
SVC_HISTORY = "sweeper-report/app/sweeping_info"
SVC_HEART_BEAT = "heart-beat"

TAG_TO_BIND = "sweeper-transmit/to_bind"
TAG_KICK_OUT = "kick_out"
# Contenido del kick_out (RobotNetWork.receiveTextMessage de la app). Solo 4 y 5 son otra sesión.
KICK_NO_HEARTBEAT = 1
KICK_NOT_LOGGED_IN = 2
KICK_NO_SESSION = 3
KICK_REPLACED_LAZY = 4
KICK_REPLACED = 5
KICK_REASONS = {
    KICK_NO_HEARTBEAT: "no recibió el latido",
    KICK_NOT_LOGGED_IN: "sin sesión iniciada",
    KICK_NO_SESSION: "el servidor perdió la sesión",
    KICK_REPLACED_LAZY: "otra sesión con la misma cuenta",
    KICK_REPLACED: "otra sesión con la misma cuenta",
}

# workMode
WORK_MODE_IDLE = 0
WORK_MODE_CLEANING = 1
WORK_MODE_PAUSED = 4
WORK_MODE_RETURNING = 5
WORK_MODE_RESUMING = 10
# Modos con su propio juego de valores (constantes WORK_MODE_* de la app). Visto con el robot:
# 35 al guardar una zona y 30 al limpiarla.
WORK_MODES_CLEANING = frozenset({
    WORK_MODE_CLEANING, WORK_MODE_RESUMING,
    2,   # manual
    6,   # punto fijo
    7,   # navegando
    20,  # espiral
    25,  # bordes
    30,  # zona
    36,  # fregado
    45,  # explorando
    81,  # alfombra
})
WORK_MODES_PAUSED = frozenset({WORK_MODE_PAUSED, 9, 27, 31, 37, 46, 82})
WORK_MODES_RETURNING = frozenset({WORK_MODE_RETURNING, 12, 13, 21, 26, 32, 38, 47, 83})
WORK_MODES_ERROR = frozenset({11, 28, 33, 39, 48, 84})
# Parado al terminar un modo, o con una zona guardada lista para arrancar (35)
WORK_MODES_IDLE = frozenset({WORK_MODE_IDLE, 14, 22, 23, 29, 35, 40, 49, 85})
WORK_MODE_ZONE_READY = 35  # zona terminada o parada
# Estados desde los que set_mode 6 arranca una zona (con el robot parado no hace nada)
WORK_MODES_ZONE_START = frozenset({WORK_MODE_PAUSED, 30, 31, WORK_MODE_ZONE_READY})

# set_mode: campo "type"
MODE_TYPE_CLEAN = 0
MODE_TYPE_DOCK = 3
MODE_TYPE_ZONE = 6  # tras set_area (ActivityCleanAreaEdit.startClean)
# set_preference: campo "type" (la app: PowWaterSettingDialog.setCleanPreference)
PREF_TYPE_WIND = 1
PREF_TYPE_WATER = 2
WIND_POWER_LEVELS = (0, 1, 2, 3, 4)  # apagada, eco, normal, turbo, auto
WATER_LEVEL_VALUES = (10, 11, 12, 13)  # sin agua, baja, media, alta
# set_mode: campo "value"
MODE_VALUE_STOP = 0
MODE_VALUE_START = 1
MODE_VALUE_PAUSE = 2

# Plantilla de los comandos "DeviceCtrl" (get_status, set_mode, getOrder6090...)
DEVICE_CTRL_BASE = {
    "begin_time": 1,
    "ctrltype": -1,
    "end_time": 1,
    "isSave": -1,
    "is_open": -1,
    "mapid": 0,
    "operation": 0,
    "result": -1,
    "type": -1,
    "value": -1,
    "voiceMode": -1,
    "volume": -1,
}

# Tipo de zona de set_area (la app: GlobalRender.getAreaByteInfo)
AREA_TYPE_CLEAN = 200
AREA_TYPE_CLEAN_TWICE = 201

# Preferencias por defecto de una estancia (si no hay programación de la que copiarlas)
DEFAULT_WIND_POWER = 2
DEFAULT_WATER_LEVEL = 10
DEFAULT_TWICE_CLEAN = 0

# Uso razonable de la nube
MIN_QUERY_INTERVAL = 30.0  # segundos entre consultas de estado/mapa al robot
HEARTBEAT_INTERVAL = 15.0  # la app manda heart-beat cada 15 s; sin él el servidor echa a los ~50 s
RECONNECT_MIN_DELAY = 10.0
RECONNECT_MAX_DELAY = 300.0
RECONNECT_AFTER_KICK = 60.0  # tras kick_out (otra sesión con la misma cuenta); se dobla en cada racha
KICK_MAX_DELAY = 1800.0  # espera máxima tras kick_out seguidos
KICK_STABLE_AFTER = 600.0  # una sesión que dura esto pone a cero la racha de expulsiones
