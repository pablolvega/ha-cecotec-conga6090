"""Integración de Home Assistant para la Cecotec Conga 6090 (nube de Cecotec/3irobotix)."""
from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conga6090 import CongaAuthError, CongaClient, CongaError
from .conga6090 import const as lib_const
from .const import CONF_TOKEN, CONF_USER_ID
from .coordinator import CongaConfigEntry, CongaCoordinator
from .frontend import async_register_frontend

PLATFORMS: list[Platform] = [
    Platform.VACUUM, Platform.SENSOR, Platform.BUTTON, Platform.IMAGE, Platform.BINARY_SENSOR, Platform.CALENDAR,
    Platform.SWITCH, Platform.TEXT, Platform.SELECT,
]


async def async_setup_entry(hass: HomeAssistant, entry: CongaConfigEntry) -> bool:
    client = CongaClient(
        async_get_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data.get(CONF_PASSWORD),
        token=entry.data.get(CONF_TOKEN),
        user_id=entry.data.get(CONF_USER_ID),
        ws_url=lib_const.DEFAULT_WS_URL,
        auto_reconnect=True,
    )
    await async_register_frontend(hass)
    coordinator = CongaCoordinator(hass, entry, client)
    await coordinator.async_load_cache()
    try:
        await client.connect()
    except CongaAuthError as err:
        await client.close()
        raise ConfigEntryAuthFailed(str(err)) from err
    except CongaError as err:
        await client.close()
        raise ConfigEntryNotReady(f"No se pudo conectar con la nube de Cecotec: {err}") from err

    entry.runtime_data = coordinator
    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        await coordinator.async_shutdown()
        raise
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: CongaConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: CongaConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded
