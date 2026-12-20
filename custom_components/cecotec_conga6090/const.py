"""Constantes de la integración Cecotec Conga 6090."""
from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "cecotec_conga6090"
MANUFACTURER: Final = "Cecotec"

CONF_TOKEN: Final = "token"
CONF_USER_ID: Final = "user_id"
CONF_ROBOT_ID: Final = "robot_id"
CONF_SCAN_INTERVAL: Final = "scan_interval"

# El usuario pidió consultar cada 30–60 s, nunca más a menudo.
MIN_SCAN_INTERVAL: Final = 30
MAX_SCAN_INTERVAL: Final = 60
DEFAULT_SCAN_INTERVAL: Final = 60

# Mapa: con el robot parado no cambia; se pide al arrancar, al acabar una limpieza y,
# como mucho, cada hora. Mientras limpia llega solo (push) cada ~10 s.
MAP_REFRESH_IDLE: Final = timedelta(hours=1)
MAP_STALE_WHILE_CLEANING: Final = timedelta(minutes=2)
# Limpiando, el robot suele mandar el mapa solo cada ~10 s; en una zona (workMode 30) no lo manda
# y hay que pedirlo. Se pide si lleva este tiempo sin llegar.
MAP_POLL_WHILE_ACTIVE: Final = timedelta(seconds=12)

STORAGE_VERSION: Final = 1
STORAGE_SAVE_DELAY: Final = 30  # s

COMMAND_CLEAN_ROOMS: Final = "clean_rooms"
COMMAND_REFRESH_MAP: Final = "refresh_map"
COMMAND_CLEAR_ZONES: Final = "clear_zones"
COMMAND_ROBOT: Final = "robot_command"

# Programaciones del robot: se leen al arrancar y, como mucho, una vez por hora.
PLANS_REFRESH = timedelta(hours=1)
# Hora del robot: no cambia sola de horario de verano/invierno. Se pone en hora al arrancar, cuando
# cambia la diferencia con UTC de la zona horaria de HA y, además, una vez al día.
TIME_SYNC_REFRESH: Final = timedelta(days=1)

SERVICE_SAVE_PLAN: Final = "save_plan"
SERVICE_DELETE_PLAN: Final = "delete_plan"
SERVICE_RENAME_ROOM: Final = "rename_room"
SERVICE_SPLIT_ROOM: Final = "split_room"
SERVICE_MERGE_ROOMS: Final = "merge_rooms"
SERVICE_CLEAN_ZONE: Final = "clean_zone"
SERVICE_CLEAN_ROOMS: Final = "clean_rooms"
SERVICE_GET_HISTORY: Final = "get_history"
HISTORY_DAYS: Final = 30
# Las coordenadas de los servicios van en milímetros del mapa, como las de la tarjeta del mapa
# (atributos calibration_points y rooms de la imagen).
MM_PER_M: Final = 1000
MAX_ZONES: Final = 5

# Días como en datetime.weekday(): el índice es el número de día (0 = lunes).
WEEKDAYS: Final = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# Nivel de agua por estancia: 0 = sin fregar; 10–13 de menos a más (la app usa 10 y 13).
WATER_LEVELS: Final = [0, 10, 11, 12, 13]

# Potencia (set_preference tipo 1): el índice es el valor que entiende el robot.
FAN_SPEEDS: Final = ("off", "eco", "normal", "turbo", "auto")
# Agua (set_preference tipo 2): opción del select → valor del robot.
WATER_OPTIONS: Final = {"off": 10, "low": 11, "medium": 12, "high": 13}
