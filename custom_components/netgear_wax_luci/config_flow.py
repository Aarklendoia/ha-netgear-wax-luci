"""Config flow: host + device password."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.device_registry import format_mac

from .api import WaxApi, WaxAuthError, WaxData, WaxError, legacy_ssl_context
from .const import CONF_TRACK_CLIENTS, DOMAIN

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {vol.Required(CONF_HOST): str, vol.Required(CONF_PASSWORD): str}
)


class WaxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def _try(
        self, host: str, password: str
    ) -> tuple[WaxData | None, WaxApi | None, str | None]:
        ctx = await self.hass.async_add_executor_job(legacy_ssl_context)
        api = WaxApi(
            async_create_clientsession(
                self.hass, verify_ssl=False, cookie_jar=aiohttp.DummyCookieJar()
            ),
            host,
            password,
            ctx,
        )
        try:
            data = await api.fetch()
        except WaxAuthError:
            _LOGGER.warning("%s refused the password", host)
            return None, None, "invalid_auth"
        except WaxError as err:
            _LOGGER.warning("Cannot talk to %s: %s", host, err)
            return None, None, "cannot_connect"
        finally:
            await api.logout()
        return data, api, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, api, error = await self._try(
                user_input[CONF_HOST], user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            else:
                await self.async_set_unique_id(
                    format_mac(data.lan_mac or user_input[CONF_HOST])
                )
                self._abort_if_unique_id_configured(
                    updates={CONF_HOST: user_input[CONF_HOST]}
                )
                return self.async_create_entry(
                    title=api.model or f"WAX {user_input[CONF_HOST]}",
                    data=user_input,
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            _, _, error = await self._try(
                entry.data[CONF_HOST], user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"host": entry.data[CONF_HOST]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return WaxOptionsFlow()


class WaxOptionsFlow(OptionsFlow):
    """Options: per-client presence tracking."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TRACK_CLIENTS,
                        default=self.config_entry.options.get(
                            CONF_TRACK_CLIENTS, False
                        ),
                    ): bool
                }
            ),
        )
