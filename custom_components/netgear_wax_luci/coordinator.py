"""Polling coordinator."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import WaxApi, WaxAuthError, WaxData, WaxError
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

type WaxConfigEntry = ConfigEntry[WaxCoordinator]


class WaxCoordinator(DataUpdateCoordinator[WaxData]):
    """Fetch everything from the access point every 30 s."""

    config_entry: WaxConfigEntry

    def __init__(self, hass: HomeAssistant, entry: WaxConfigEntry, api: WaxApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.api = api

    async def _async_update_data(self) -> WaxData:
        try:
            return await self.api.fetch()
        except WaxAuthError as err:
            # Stop polling: retrying a wrong password would trip the AP's
            # brute-force lockout.
            raise ConfigEntryAuthFailed("password refused by the access point") from err
        except WaxError as err:
            raise UpdateFailed(str(err)) from err
