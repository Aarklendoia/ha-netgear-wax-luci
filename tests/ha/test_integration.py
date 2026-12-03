import json
import pathlib
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.netgear_wax_luci import api
from custom_components.netgear_wax_luci.const import CONF_TRACK_CLIENTS, DOMAIN

FIX = pathlib.Path(__file__).parents[1] / "fixtures"
OVERVIEW = json.loads((FIX / "overview.json").read_text())
IFACE = json.loads((FIX / "iface.json").read_text())
LAN_MAC = "02:00:00:00:78:f8"


def _data():
    wan, radios, ssids, clients = api.parse_overview(OVERVIEW)
    lan = api.parse_ifaces(IFACE, ssids)
    return api.WaxData(
        ip=wan["ipaddr"],
        uptime_s=wan["uptime"],
        lan_mac=LAN_MAC,
        lan_rx_bytes=lan["rx_bytes"],
        lan_tx_bytes=lan["tx_bytes"],
        radios=radios,
        ssids=ssids,
        clients=clients,
    )


async def _fake_fetch(self):
    self.model, self.firmware = "WAX214", "2.1.1.3"
    return _data()


async def _noop(self):
    return None


@pytest.fixture
def mock_ap():
    with (
        patch.object(api.WaxApi, "fetch", _fake_fetch),
        patch.object(api.WaxApi, "logout", _noop),
    ):
        yield


async def test_config_flow(hass, mock_ap):
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert r["type"] is FlowResultType.FORM
    r = await hass.config_entries.flow.async_configure(
        r["flow_id"], {CONF_HOST: "192.168.1.20", CONF_PASSWORD: "pw"}
    )
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "WAX214"
    assert r["result"].unique_id == LAN_MAC
    await hass.async_block_till_done()


async def test_config_flow_bad_password(hass):
    async def bad(self):
        raise api.WaxAuthError

    with (
        patch.object(api.WaxApi, "fetch", bad),
        patch.object(api.WaxApi, "logout", _noop),
    ):
        r = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {CONF_HOST: "h", CONF_PASSWORD: "x"}
        )
    assert r["errors"] == {"base": "invalid_auth"}


async def test_setup_entities(hass, mock_ap):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=LAN_MAC,
        data={CONF_HOST: "192.168.1.20", CONF_PASSWORD: "pw"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    states = {s.entity_id: s for s in hass.states.async_all()}
    for eid, st in sorted(states.items()):
        print(eid, st.state, st.attributes.get("friendly_name"))
    assert states["sensor.wax214_wi_fi_clients"].state == "9"
    assert states["sensor.wax214_2_4_ghz_clients"].state == "6"
    assert states["sensor.wax214_5_ghz_channel"].state == "40"
    assert float(states["sensor.wax214_lan_received"].state) == pytest.approx(
        2.06, abs=0.01
    )
    assert states["sensor.wax214_boot_time"].state.startswith("20")
    ssid = [
        s
        for s in states.values()
        if s.entity_id.startswith("binary_sensor.") and "homenet" in s.entity_id
    ]
    assert len(ssid) == 2 and all(s.state == "on" for s in ssid)
    assert not any(s.entity_id.startswith("device_tracker.") for s in states.values())
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_trackers_option(hass, mock_ap):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=LAN_MAC,
        data={CONF_HOST: "h", CONF_PASSWORD: "pw"},
        options={CONF_TRACK_CLIENTS: True},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    reg = er.async_get(hass)
    trackers = [e for e in reg.entities.values() if e.domain == "device_tracker"]
    assert len(trackers) == 9 and all(e.disabled_by for e in trackers)


async def test_auth_failure_starts_reauth(hass):
    async def bad(self):
        raise api.WaxAuthError

    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=LAN_MAC, data={CONF_HOST: "h", CONF_PASSWORD: "pw"}
    )
    entry.add_to_hass(hass)
    with (
        patch.object(api.WaxApi, "fetch", bad),
        patch.object(api.WaxApi, "logout", _noop),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)
