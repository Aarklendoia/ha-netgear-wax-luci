"""NETGEAR WAX access points running the LuCI web UI (WAX214)."""

from __future__ import annotations

import aiohttp
from homeassistant.const import CONF_HOST, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import WaxApi, legacy_ssl_context
from .coordinator import WaxConfigEntry, WaxCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.DEVICE_TRACKER, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: WaxConfigEntry) -> bool:
    """Set up from a config entry."""
    # Own cookie jar: the session cookie must not leak into HA's shared session.
    session = async_create_clientsession(
        hass, verify_ssl=False, cookie_jar=aiohttp.DummyCookieJar()
    )
    ctx = await hass.async_add_executor_job(legacy_ssl_context)
    api = WaxApi(session, entry.data[CONF_HOST], entry.data[CONF_PASSWORD], ctx)
    coordinator = WaxCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WaxConfigEntry) -> bool:
    """Unload, and log out so the AP frees the session slot."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.api.logout()
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: WaxConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
