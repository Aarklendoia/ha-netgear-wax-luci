"""Diagnostics. The parsed data never holds Wi-Fi keys; the password is redacted."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import WaxConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WaxConfigEntry
) -> dict[str, Any]:
    """Return diagnostics."""
    coordinator = entry.runtime_data
    data = asdict(coordinator.data) if coordinator.data else None
    if data:
        # Client MACs identify people's devices: keep only the last 2 bytes.
        data["clients"] = {
            "xx:xx:xx:xx:" + mac[-5:]: {**c, "mac": None}
            for mac, c in data["clients"].items()
        }
    return {
        "entry": async_redact_data(dict(entry.data), {CONF_PASSWORD}),
        "options": dict(entry.options),
        "model": coordinator.api.model,
        "firmware": coordinator.api.firmware,
        "data": data,
    }
