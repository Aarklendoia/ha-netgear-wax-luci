"""Base entity."""

from __future__ import annotations

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import WaxCoordinator


class WaxEntity(CoordinatorEntity[WaxCoordinator]):
    """Entity attached to the access point device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WaxCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        uid = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{uid}_{key}"
        connections = set()
        if coordinator.data and coordinator.data.lan_mac:
            connections.add((CONNECTION_NETWORK_MAC, coordinator.data.lan_mac))
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid)},
            connections=connections,
            manufacturer=MANUFACTURER,
            model=coordinator.api.model or "WAX",
            sw_version=coordinator.api.firmware,
            name=coordinator.api.model or "NETGEAR WAX",
            configuration_url=f"https://{entry.data[CONF_HOST]}",
        )
