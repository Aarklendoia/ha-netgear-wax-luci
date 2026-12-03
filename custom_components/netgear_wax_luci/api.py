"""Client for the LuCI-based web UI of NETGEAR WAX214 access points.

Login protocol (firmware 2.1.x), reverse-engineered from the login page:
  POST /cgi-bin/luci  username=admin, password=md5(password + "\\n"), agree=1
  with cookie is_login=1. The answer sets a ``sysauth`` cookie and embeds
  ``/cgi-bin/luci/;stok=<token>`` links; every later request goes through
  that path.

Only two read-only endpoints are used:
  admin/status/overview?status=1         radios, SSIDs, associated clients
  admin/network/iface_status2/<ifaces>   per-interface traffic counters

``iface_status2`` also returns the raw UCI wireless config, Wi-Fi keys and
WPS PINs included. This module never keeps that part: ``parse_ifaces`` reads
counters only and drops everything else on the floor.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import ssl
import warnings
from dataclasses import dataclass, field
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)
LOGIN_PATH = "/cgi-bin/luci"
STOK_RE = re.compile(r"/cgi-bin/luci/;stok=([0-9A-Za-z]+)")
FW_RE = re.compile(r"Firmware Version\s*:\s*V?([0-9][0-9.]*)")
MODEL_RE = re.compile(r"<title>\s*([^<]+?)\s*</title>", re.IGNORECASE)
IFACES = "99,guest,lan,mgmt"
TIMEOUT = aiohttp.ClientTimeout(total=20)


def legacy_ssl_context() -> ssl.SSLContext:
    """TLS context for the AP's self-signed, old-fashioned HTTPS server.

    Verification is off (self-signed cert) and the OpenSSL security level is
    lowered so TLS 1.0/1.1, SHA-1 signatures and small keys, still common on
    embedded uhttpd builds, do not make the handshake fail. Build it outside
    the event loop: loading the defaults touches the disk.
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        ctx.minimum_version = ssl.TLSVersion.TLSv1
    ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    return ctx


class WaxError(Exception):
    """Generic communication error."""


class WaxAuthError(WaxError):
    """The access point refused the password."""


@dataclass
class WaxClient:  # pylint: disable=too-many-instance-attributes
    """Associated Wi-Fi station."""

    mac: str
    band: str
    ssid: str
    rssi: int | None
    mode: str | None
    rx_rate_mbps: float | None
    rx_kbytes: int | None
    tx_kbytes: int | None
    idle_s: int | None


@dataclass
class WaxRadio:  # pylint: disable=too-many-instance-attributes
    """One radio (2.4 GHz or 5 GHz)."""

    device: str
    band: str
    up: bool
    channel: int | None
    frequency_ghz: float | None
    htmode: str | None
    hwmode: str | None
    txpower_dbm: int | None
    noise_dbm: int | None
    bitrate_mbps: float | None
    ssids: list[str] = field(default_factory=list)


@dataclass
class WaxSsid:
    """One broadcast SSID on one radio, with its traffic counters."""

    key: str  # ifname, e.g. ath0
    ssid: str
    band: str
    up: bool
    rx_bytes: int | None = None
    tx_bytes: int | None = None


@dataclass
class WaxData:  # pylint: disable=too-many-instance-attributes
    """Everything one poll returns."""

    ip: str | None
    uptime_s: int | None
    lan_mac: str | None
    lan_rx_bytes: int | None
    lan_tx_bytes: int | None
    radios: dict[str, WaxRadio]
    ssids: dict[str, WaxSsid]
    clients: dict[str, WaxClient]


def password_hash(password: str) -> str:
    """Hash the password the way the login page's JavaScript does."""
    return hashlib.md5((password + "\n").encode()).hexdigest()


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _kbytes(value: Any) -> int | None:
    """'3491Kb' -> 3491 (the UI shows kilobytes with a 'Kb' suffix)."""
    match = re.match(r"\s*([0-9]+)", str(value or ""))
    return int(match.group(1)) if match else None


def _rate_mbps(value: Any) -> float | None:
    """'26M' -> 26.0, '1.2G' -> 1200.0, '800K' -> 0.8."""
    match = re.match(r"\s*([0-9.]+)\s*([KMG]?)", str(value or ""), re.IGNORECASE)
    if not match:
        return None
    num = float(match.group(1))
    return num * {"K": 0.001, "M": 1.0, "G": 1000.0, "": 1.0}[match.group(2).upper()]


def _bitrate_mbps(value: Any, unit: Any) -> float | None:
    num = _float(value)
    if num is None:
        return None
    unit = str(unit or "").strip().lower()
    if unit.startswith("gb"):
        return round(num * 1000, 1)
    if unit.startswith("kb"):
        return round(num / 1000, 3)
    return num


def band_of(radio: dict[str, Any]) -> str:
    """'2.4' or '5', from the radio's band flags or frequency."""
    band = radio.get("band") or {}
    if band.get("a") or band.get("ac"):
        return "5"
    freq = _float(radio.get("frequency"))
    if freq is not None:
        return "5" if freq > 4 else "2.4"
    return "2.4"


def parse_overview(data: dict[str, Any]) -> tuple[dict, dict, dict, dict]:
    """Return (wan, radios, ssids, clients) from overview?status=1."""
    radios: dict[str, WaxRadio] = {}
    ssids: dict[str, WaxSsid] = {}
    clients: dict[str, WaxClient] = {}

    for radio in data.get("wifinets") or []:
        opmode = str(radio.get("opmode") or "")
        if opmode.startswith("mon"):  # wifi2: scan-only radio
            continue
        device = str(radio.get("device") or "")
        band = band_of(radio)
        main = None
        for net in radio.get("networks") or []:
            if net.get("nmode") != opmode or net.get("mode") != "Master":
                continue
            if str(net.get("nawds")) == "1":
                continue
            ifname = str(net.get("ifname") or "")
            if ifname.startswith(("mgmt", "scan")):
                continue
            ssid = str(net.get("ssid") or "")
            up = bool(net.get("up")) and str(net.get("bssid") or "") not in (
                "",
                "00:00:00:00:00:00",
            )
            if up and main is None:
                main = net
            ssids[ifname] = WaxSsid(key=ifname, ssid=ssid, band=band, up=up)
            for mac, sta in (net.get("assoclist") or {}).items():
                clients[mac.lower()] = WaxClient(
                    mac=mac.lower(),
                    band=band,
                    ssid=ssid,
                    rssi=_int(sta.get("rssi")),
                    mode=sta.get("MODE"),
                    rx_rate_mbps=_rate_mbps(sta.get("RXRATE")),
                    rx_kbytes=_kbytes(sta.get("rx_bytes")),
                    tx_kbytes=_kbytes(sta.get("tx_bytes")),
                    idle_s=_int(sta.get("idle")),
                )
        main = main or {}
        radios[device] = WaxRadio(
            device=device,
            band=band,
            up=bool(radio.get("up")),
            channel=_int(radio.get("channel")),
            frequency_ghz=_float(radio.get("frequency")),
            htmode=radio.get("htmode"),
            hwmode=radio.get("hwmode"),
            txpower_dbm=_int(main.get("txpower")) if main else None,
            noise_dbm=_int(main.get("noise")) if main else None,
            bitrate_mbps=_bitrate_mbps(main.get("bitrate"), main.get("bitrate_unit"))
            if main
            else None,
            ssids=sorted({s.ssid for s in ssids.values() if s.band == band and s.up}),
        )
    return data.get("wan") or {}, radios, ssids, clients


def parse_ifaces(data: list[dict[str, Any]], ssids: dict[str, WaxSsid]) -> dict:
    """Fill SSID counters and return the LAN bridge counters.

    Reads counters only; the ``id.iwdata`` block (raw wireless config with
    keys) is never looked at.
    """
    lan: dict[str, Any] = {}
    for iface in data or []:
        if not isinstance(iface, dict):
            continue
        if iface.get("id") == "lan":
            lan = {
                "mac": iface.get("macaddr"),
                "rx_bytes": _int(iface.get("rx_bytes")),
                "tx_bytes": _int(iface.get("tx_bytes")),
            }
            continue
        ssid = ssids.get(str(iface.get("ifname") or ""))
        if ssid is not None:
            ssid.rx_bytes = _int(iface.get("rx_bytes"))
            ssid.tx_bytes = _int(iface.get("tx_bytes"))
    return lan


class WaxApi:
    """Session-keeping client. One login, reused until the AP drops it."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        password: str,
        ssl_context: ssl.SSLContext | bool = False,
    ) -> None:
        self._session = session
        self._ssl = ssl_context
        self._base = f"https://{host}"
        self._pw_hash = password_hash(password)
        self._stok: str | None = None
        self._cookies: dict[str, str] = {"is_login": "1"}
        self._lock = asyncio.Lock()
        self.firmware: str | None = None
        self.model: str | None = None

    async def _request(self, method: str, path: str, **kwargs) -> tuple[int, str]:
        """One HTTP call. Cookies are handled here, not by aiohttp's jar.

        aiohttp's default jar silently drops cookies set by a bare IP address,
        and the AP sets ``sysauth`` with an odd ``path=/cgi-bin/luci/;stok=``.
        So we keep them ourselves and always send them, like the browser does.
        """
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in self._cookies.items())}
        try:
            async with self._session.request(
                method,
                self._base + path,
                ssl=self._ssl,
                timeout=TIMEOUT,
                allow_redirects=False,
                headers=headers,
                **kwargs,
            ) as resp:
                for name, morsel in resp.cookies.items():
                    if morsel.value:
                        self._cookies[name] = morsel.value
                    elif name != "is_login":
                        self._cookies.pop(name, None)
                return resp.status, await resp.text(errors="replace")
        except (TimeoutError, aiohttp.ClientError) as err:
            raise WaxError(f"{method} {path}: {type(err).__name__}: {err}") from err

    async def login(self) -> None:
        """Log in and store the session token."""
        self._cookies = {"is_login": "1"}
        status, page = await self._request("GET", LOGIN_PATH)
        if fw := FW_RE.search(page):
            self.firmware = fw.group(1)
        if title := MODEL_RE.search(page):
            self.model = title.group(1)
        status, page = await self._request(
            "POST",
            LOGIN_PATH,
            data={"username": "admin", "password": self._pw_hash, "agree": "1"},
        )
        match = STOK_RE.search(page)
        if not match:
            self._stok = None
            if "password_plain_text" in page or status in (401, 403):
                raise WaxAuthError("login refused")
            raise WaxError(f"no session token in login answer (HTTP {status})")
        self._stok = match.group(1)

    async def logout(self) -> None:
        """Close the session; the AP limits concurrent logins."""
        if not self._stok:
            return
        with contextlib.suppress(WaxError):
            await self._request("GET", f"/cgi-bin/luci/;stok={self._stok}/admin/logout")
        self._stok = None

    async def _get_json(self, path: str) -> Any:
        """GET a JSON page, logging in again once if the session expired."""
        for attempt in (1, 2):
            if not self._stok:
                await self.login()
            status, body = await self._request(
                "GET", f"/cgi-bin/luci/;stok={self._stok}/{path}"
            )
            try:
                if status == 200:
                    return json.loads(body)
            except ValueError:
                pass
            # HTML login page, 403 or redirect: the session is gone.
            _LOGGER.debug(
                "%s: HTTP %s, %s",
                path,
                status,
                body[:200].replace(self._stok or "\0", "XXX"),
            )
            self._stok = None
            if attempt == 2:
                raise WaxError(f"unexpected answer for {path} (HTTP {status})")
        return None

    async def fetch(self) -> WaxData:
        """One full poll."""
        async with self._lock:
            overview = await self._get_json("admin/status/overview?status=1")
            ifaces = await self._get_json(f"admin/network/iface_status2/{IFACES}")
        wan, radios, ssids, clients = parse_overview(overview or {})
        lan = parse_ifaces(ifaces if isinstance(ifaces, list) else [], ssids)
        return WaxData(
            ip=wan.get("ipaddr"),
            uptime_s=_int(wan.get("uptime")),
            lan_mac=(lan.get("mac") or "").lower() or None,
            lan_rx_bytes=lan.get("rx_bytes"),
            lan_tx_bytes=lan.get("tx_bytes"),
            radios=radios,
            ssids=ssids,
            clients=clients,
        )
