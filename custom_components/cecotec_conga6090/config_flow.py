"""Configuración desde la interfaz: usuario y contraseña de la cuenta Cecotec."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .conga6090 import CongaAuthError, CongaClient, CongaError, Device
from .conga6090 import const as lib_const
from .const import (
    CONF_ROBOT_ID,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import CongaConfigEntry

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema({
    vol.Required(CONF_USERNAME): TextSelector(
        TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")),
    vol.Required(CONF_PASSWORD): TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")),
})
REAUTH_SCHEMA = vol.Schema({
    vol.Required(CONF_PASSWORD): TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")),
})


@dataclass
class _Login:
    token: str
    user_id: int
    devices: list[Device]


async def _validate(hass: HomeAssistant, username: str, password: str) -> _Login:
    """Inicia sesión una vez para comprobar las credenciales y listar los robots."""
    client = CongaClient(async_get_clientsession(hass), username, password, ws_url=lib_const.DEFAULT_WS_URL)
    try:
        await client.connect()
        devices = await client.get_devices()
        if not devices and client.bind_list:
            devices = [Device(rid, "Conga 6090", "CRL30S", "", True) for rid in client.bind_list]
        assert client.token is not None and client.user_id is not None
        return _Login(client.token, client.user_id, devices)
    finally:
        await client.close()


def _errors_for(err: Exception) -> str:
    if isinstance(err, CongaAuthError):
        return "invalid_auth"
    if isinstance(err, CongaError):
        return "cannot_connect"
    _LOGGER.exception("Error inesperado al iniciar sesión")
    return "unknown"


class CongaConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._username = ""
        self._password = ""
        self._login: _Login | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._username = user_input[CONF_USERNAME].strip()
            self._password = user_input[CONF_PASSWORD]
            try:
                self._login = await _validate(self.hass, self._username, self._password)
            except Exception as err:  # noqa: BLE001
                errors["base"] = _errors_for(err)
            else:
                if not self._login.devices:
                    errors["base"] = "no_robots"
                elif len(self._login.devices) == 1:
                    return await self._create(self._login.devices[0])
                else:
                    return await self.async_step_robot()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {CONF_USERNAME: self._username} if self._username else {}),
            errors=errors,
        )

    async def async_step_robot(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._login is not None
        if user_input is not None:
            robot_id = int(user_input[CONF_ROBOT_ID])
            device = next(d for d in self._login.devices if d.robot_id == robot_id)
            return await self._create(device)
        options = [SelectOptionDict(value=str(d.robot_id), label=f"{d.name} ({d.model})")
                   for d in self._login.devices]
        return self.async_show_form(
            step_id="robot",
            data_schema=vol.Schema({vol.Required(CONF_ROBOT_ID): SelectSelector(
                SelectSelectorConfig(options=options))}),
        )

    async def _create(self, device: Device) -> ConfigFlowResult:
        assert self._login is not None
        await self.async_set_unique_id(str(device.robot_id))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=device.name,
            data={
                CONF_USERNAME: self._username,
                CONF_PASSWORD: self._password,
                CONF_TOKEN: self._login.token,
                CONF_USER_ID: self._login.user_id,
                CONF_ROBOT_ID: device.robot_id,
            },
        )

    # -------------------------------------------------------------- reautenticación

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                login = await _validate(self.hass, entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])
            except Exception as err:  # noqa: BLE001
                errors["base"] = _errors_for(err)
            else:
                return self.async_update_reload_and_abort(entry, data_updates={
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                    CONF_TOKEN: login.token,
                    CONF_USER_ID: login.user_id,
                })
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
            description_placeholders={"username": entry.data[CONF_USERNAME]},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: CongaConfigEntry) -> CongaOptionsFlow:
        return CongaOptionsFlow()


class CongaOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])})
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required(CONF_SCAN_INTERVAL, default=current): NumberSelector(
                NumberSelectorConfig(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL, step=5,
                                     unit_of_measurement="s", mode=NumberSelectorMode.SLIDER))}),
        )
