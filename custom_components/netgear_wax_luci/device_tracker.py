"""Optional presence tracking of Wi-Fi clients (off by default)."""

from __future__ import annotations

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_TRACK_CLIENTS
from .coordinator import WaxConfigEntry, WaxCoordinator

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WaxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one tracker per client MAC seen, if the option is on."""
    if not entry.options.get(CONF_TRACK_CLIENTS, False):
        return
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_clients() -> None:
        new = [m for m in coordinator.data.clients if m not in known]
        known.update(new)
        if new:
            async_add_entities(WaxClientTracker(coordinator, mac) for mac in new)

    _add_clients()
    entry.async_on_unload(coordinator.async_add_listener(_add_clients))


class WaxClientTracker(CoordinatorEntity[WaxCoordinator], ScannerEntity):
    """A Wi-Fi station, home while associated with the access point."""

    # HA convention for router trackers: new ones start disabled.
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: WaxCoordinator, mac: str) -> None:
        super().__init__(coordinator)
        self._mac = mac
        uid = coordinator.config_entry.unique_id or coordinator.config_entry.entry_id
        self._attr_unique_id = f"{uid}_client_{mac}"
        self._attr_name = mac

    @property
    def mac_address(self) -> str:
        return self._mac

    @property
    def is_connected(self) -> bool:
        return self._mac in self.coordinator.data.clients

    @property
    def extra_state_attributes(self) -> dict:
        client = self.coordinator.data.clients.get(self._mac)
        if not client:
            return {}
        return {
            "band": client.band,
            "ssid": client.ssid,
            "rssi": client.rssi,
            "mode": client.mode,
            "rx_rate_mbps": client.rx_rate_mbps,
            "idle_s": client.idle_s,
        }
