"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import WaxData, WaxRadio
from .coordinator import WaxConfigEntry, WaxCoordinator
from .entity import WaxEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class WaxSensorDescription(SensorEntityDescription):
    """Device-level sensor."""

    value_fn: Callable[[WaxData], datetime | int | float | None]


def _boot_time(data: WaxData) -> datetime | None:
    if data.uptime_s is None:
        return None
    # Rounded to the minute so the state does not change on every poll.
    boot = dt_util.utcnow() - timedelta(seconds=data.uptime_s)
    return boot.replace(second=0, microsecond=0)


DEVICE_SENSORS: tuple[WaxSensorDescription, ...] = (
    WaxSensorDescription(
        key="clients",
        translation_key="clients",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: len(d.clients),
    ),
    WaxSensorDescription(
        key="clients_24",
        translation_key="clients_24",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: sum(1 for c in d.clients.values() if c.band == "2.4"),
    ),
    WaxSensorDescription(
        key="clients_5",
        translation_key="clients_5",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: sum(1 for c in d.clients.values() if c.band == "5"),
    ),
    WaxSensorDescription(
        key="lan_rx",
        translation_key="lan_rx",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d.lan_rx_bytes,
    ),
    WaxSensorDescription(
        key="lan_tx",
        translation_key="lan_tx",
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d.lan_tx_bytes,
    ),
    WaxSensorDescription(
        key="boot_time",
        translation_key="boot_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_boot_time,
    ),
)


@dataclass(frozen=True, kw_only=True)
class WaxRadioSensorDescription(SensorEntityDescription):
    """Per-radio sensor."""

    value_fn: Callable[[WaxRadio], int | float | None]


RADIO_SENSORS: tuple[WaxRadioSensorDescription, ...] = (
    WaxRadioSensorDescription(
        key="channel",
        translation_key="channel",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda r: r.channel,
    ),
    WaxRadioSensorDescription(
        key="txpower",
        translation_key="txpower",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda r: r.txpower_dbm,
    ),
    WaxRadioSensorDescription(
        key="noise",
        translation_key="noise",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda r: r.noise_dbm,
    ),
    WaxRadioSensorDescription(
        key="bitrate",
        translation_key="bitrate",
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda r: r.bitrate_mbps,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WaxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        WaxSensor(coordinator, desc) for desc in DEVICE_SENSORS
    ]
    for device, radio in coordinator.data.radios.items():
        entities.extend(
            WaxRadioSensor(coordinator, desc, device, radio.band)
            for desc in RADIO_SENSORS
        )
    async_add_entities(entities)


class WaxSensor(WaxEntity, SensorEntity):
    """Device-level sensor."""

    entity_description: WaxSensorDescription

    def __init__(self, coordinator: WaxCoordinator, desc: WaxSensorDescription) -> None:
        super().__init__(coordinator, desc.key)
        self.entity_description = desc

    @property
    def native_value(self):
        return self.entity_description.value_fn(self.coordinator.data)


class WaxRadioSensor(WaxEntity, SensorEntity):
    """Per-radio sensor."""

    entity_description: WaxRadioSensorDescription

    def __init__(
        self,
        coordinator: WaxCoordinator,
        desc: WaxRadioSensorDescription,
        device: str,
        band: str,
    ) -> None:
        super().__init__(coordinator, f"{device}_{desc.key}")
        self.entity_description = desc
        self._device = device
        self._attr_translation_placeholders = {"band": band}

    @property
    def available(self) -> bool:
        return super().available and self._device in self.coordinator.data.radios

    @property
    def native_value(self):
        return self.entity_description.value_fn(
            self.coordinator.data.radios[self._device]
        )
