# NETGEAR WAX (LuCI) for Home Assistant

Local integration for NETGEAR business access points whose web UI is the
LuCI-based one (`https://<ip>/cgi-bin/luci`), such as the **WAX214**
(tested on firmware 2.1.1.3). The existing `netgear` (consumer routers) and
`rroller/netgear` (WAX610/620, `/socketCommunication` API) integrations do
not speak to these models.

## What you get

| Entity | Notes |
| --- | --- |
| Wi-Fi clients (total, 2.4 GHz, 5 GHz) | from the association lists |
| LAN received / sent | byte counters of `br-lan`, `total_increasing` |
| Boot time | diagnostic |
| Radio 2.4 / 5 GHz | running state, diagnostic |
| Channel, transmit power, max bitrate, noise per radio | diagnostic (noise disabled by default) |
| One binary sensor per broadcast SSID and band | attributes: interface, clients, rx/tx bytes |
| Optional device trackers | one per Wi-Fi client, created disabled; enable in the options |

Polling every 30 s, one login reused until the access point drops it, then a
transparent re-login. The session is closed on unload because the device
limits concurrent logins.

## Installation

HACS → custom repositories → this repository, category *Integration*; or
copy `custom_components/netgear_wax_luci` into your `config/custom_components`.
Restart, then *Settings → Devices & services → Add integration → NETGEAR WAX (LuCI)*.
Only the device password is asked: the user name is always `admin`.

## Security notes

* The access point only serves HTTPS with a self-signed certificate, so TLS
  verification is off for this host only (own HTTP session, own cookie jar).
* The interface-status endpoint returns the whole wireless configuration,
  **Wi-Fi keys and WPS PINs included**. The integration reads traffic
  counters out of it and nothing else; no key is kept in memory beyond the
  parse, logged, exposed as an attribute or written to diagnostics.
* A wrong password stops polling and asks for a new one (re-auth) instead of
  retrying: the device locks the login after repeated failures.

## How it talks to the device

```
POST /cgi-bin/luci   username=admin  password=md5(password + "\n")  agree=1
                     cookie is_login=1         → sysauth cookie + ;stok=<token>
GET  /cgi-bin/luci/;stok=<token>/admin/status/overview?status=1
GET  /cgi-bin/luci/;stok=<token>/admin/network/iface_status2/99,guest,lan,mgmt
GET  /cgi-bin/luci/;stok=<token>/admin/logout
```

## Development

```
pip install pytest-homeassistant-custom-component
pytest tests
```

`tests/test_api.py` runs the client against a fake HTTPS access point built
from real (anonymised, key-free) WAX214 answers.
