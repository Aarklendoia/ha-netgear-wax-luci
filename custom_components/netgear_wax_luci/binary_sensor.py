"""Binary sensors: radio and SSID state."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import WaxConfigEntry, WaxCoordinator
from .entity import WaxEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WaxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up radio sensors now, SSID sensors as SSIDs get enabled."""
    coordinator = entry.runtime_data
    async_add_entities(
        WaxRadioBinarySensor(coordinator, device, radio.band)
        for device, radio in coordinator.data.radios.items()
    )

    known: set[str] = set()

    @callback
    def _add_ssids() -> None:
        # Only SSIDs that are (or were) broadcast: the AP carries 8 slots per
        # radio, mostly unused defaults that would just clutter HA.
        new = [
            WaxSsidBinarySensor(coordinator, key)
            for key, ssid in coordinator.data.ssids.items()
            if ssid.up and key not in known
        ]
        known.update(e.ssid_key for e in new)
        if new:
            async_add_entities(new)

    _add_ssids()
    entry.async_on_unload(coordinator.async_add_listener(_add_ssids))


class WaxRadioBinarySensor(WaxEntity, BinarySensorEntity):
    """Radio on/off."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "radio"

    def __init__(self, coordinator: WaxCoordinator, device: str, band: str) -> None:
        super().__init__(coordinator, f"{device}_radio")
        self._device = device
        self._attr_translation_placeholders = {"band": band}

    @property
    def is_on(self) -> bool:
        radio = self.coordinator.data.radios.get(self._device)
        return bool(radio and radio.up)


class WaxSsidBinarySensor(WaxEntity, BinarySensorEntity):
    """One SSID broadcast on one band."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "ssid"

    def __init__(self, coordinator: WaxCoordinator, key: str) -> None:
        super().__init__(coordinator, f"ssid_{key}")
        self.ssid_key = key
        ssid = coordinator.data.ssids[key]
        self._attr_translation_placeholders = {"ssid": ssid.ssid, "band": ssid.band}

    @property
    def is_on(self) -> bool:
        ssid = self.coordinator.data.ssids.get(self.ssid_key)
        return bool(ssid and ssid.up)

    @property
    def extra_state_attributes(self) -> dict:
        ssid = self.coordinator.data.ssids.get(self.ssid_key)
        if not ssid:
            return {}
        clients = sum(
            1
            for c in self.coordinator.data.clients.values()
            if c.ssid == ssid.ssid and c.band == ssid.band
        )
        return {
            "interface": ssid.key,
            "clients": clients,
            "rx_bytes": ssid.rx_bytes,
            "tx_bytes": ssid.tx_bytes,
        }
