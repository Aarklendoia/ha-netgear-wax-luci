"""API tests against real WAX214 answers and a fake access point."""

import json
import pathlib
import ssl
import sys

import aiohttp
import pytest
from aiohttp import web

ROOT = pathlib.Path(__file__).parent
sys.path.insert(0, str(ROOT.parent / "custom_components" / "netgear_wax_luci"))
import api

OVERVIEW = json.loads((ROOT / "fixtures" / "overview.json").read_text())
IFACE = json.loads((ROOT / "fixtures" / "iface.json").read_text())
LOGIN_PAGE = """<title>WAX214</title><span>Firmware Version : V2.1.1.3</span>
<input id="password_plain_text" name="password_plain_text" type="password">"""


def test_password_hash_matches_login_page_js():
    # hex_md5(password + "\n")
    import hashlib

    assert api.password_hash("secret") == hashlib.md5(b"secret\n").hexdigest()


def test_parse_overview():
    wan, radios, ssids, clients = api.parse_overview(OVERVIEW)
    assert wan["uptime"] == 5019022
    assert set(radios) == {"wifi0", "wifi1"}  # wifi2 is the scan radio
    r24, r5 = radios["wifi0"], radios["wifi1"]
    assert (r24.band, r24.channel, r24.txpower_dbm, r24.bitrate_mbps) == (
        "2.4",
        3,
        16,
        286.8,
    )
    assert (r5.band, r5.channel, r5.htmode, r5.bitrate_mbps) == (
        "5",
        40,
        "HT80",
        1201.0,
    )
    assert r24.ssids == ["HomeNet"] and r5.ssids == ["HomeNet"]
    up = {k for k, s in ssids.items() if s.up}
    assert up == {"ath0", "ath1"}
    assert "mgmt0" not in ssids and "ath08" not in ssids  # config SSID, WDS
    assert len(clients) == 9
    assert sum(c.band == "2.4" for c in clients.values()) == 6
    c = clients["xx:xx:xx:xx:7a:1b"]
    assert (c.band, c.rssi, c.rx_rate_mbps, c.tx_kbytes, c.mode) == (
        "5",
        -69,
        65.0,
        2549200,
        "11NA",
    )


def test_parse_ifaces_reads_counters_only():
    _, _, ssids, _ = api.parse_overview(OVERVIEW)
    lan = api.parse_ifaces(IFACE, ssids)
    assert lan == {
        "mac": "xx:xx:xx:xx:78:F8",
        "rx_bytes": 2062456125,
        "tx_bytes": 8071749875,
    }
    assert ssids["ath0"].rx_bytes == 43368006406
    assert ssids["ath1"].tx_bytes == 216737190239


@pytest.mark.parametrize(
    ("raw", "mbps"),
    [("26M", 26.0), ("1.2G", 1200.0), ("800K", 0.8), ("", None), (None, None)],
)
def test_rate(raw, mbps):
    assert api._rate_mbps(raw) == mbps


def test_no_secret_reaches_parsed_data():
    """Feed a payload with keys in iwdata; nothing of it may come out."""
    poisoned = [dict(i) for i in IFACE]
    poisoned[4] = {
        **poisoned[4],
        "id": {"iwdata": {"key": "TOPSECRET", "wps_pin": "12345670"}},
    }
    _, _, ssids, _ = api.parse_overview(OVERVIEW)
    out = repr(api.parse_ifaces(poisoned, ssids)) + repr(ssids)
    assert "TOPSECRET" not in out and "12345670" not in out


# ---------------------------------------------------------------- fake AP
class FakeAP:
    def __init__(self, password):
        self.good = api.password_hash(password)
        self.tokens = set()
        self.logins = self.logouts = 0

    def app(self):
        app = web.Application()
        app.router.add_route("*", "/cgi-bin/luci", self.login)
        app.router.add_get("/cgi-bin/luci/{rest:.*}", self.page)
        return app

    async def login(self, request):
        if request.method == "GET":
            return web.Response(text=LOGIN_PAGE, content_type="text/html")
        form = await request.post()
        if (
            form.get("password") != self.good
            or form.get("username") != "admin"
            or request.cookies.get("is_login") != "1"
        ):
            return web.Response(text=LOGIN_PAGE, content_type="text/html")
        self.logins += 1
        tok = f"tok{self.logins}"
        self.tokens.add(tok)
        resp = web.Response(
            text=f'<a href="/cgi-bin/luci/;stok={tok}/admin/logout">x</a>',
            content_type="text/html",
        )
        # Same odd path as the real AP; cookie set by a bare IP address.
        resp.set_cookie("sysauth", "s" + tok, path=f"/cgi-bin/luci/;stok={tok}")
        return resp

    async def page(self, request):
        rest = request.match_info["rest"]
        tok = rest.split("/", 1)[0].removeprefix(";stok=")
        # The real AP wants the stok in the URL *and* the sysauth cookie.
        if tok not in self.tokens or request.cookies.get("sysauth") != "s" + tok:
            return web.Response(text=LOGIN_PAGE, content_type="text/html")
        if rest.endswith("admin/logout"):
            self.tokens.discard(tok)
            self.logouts += 1
            return web.Response(status=302, headers={"Location": "/cgi-bin/luci"})
        if "admin/status/overview" in rest:
            return web.json_response(OVERVIEW)
        if "admin/network/iface_status2/" in rest:
            return web.json_response(IFACE)
        return web.Response(status=404)


@pytest.fixture
async def fake_ap(tmp_path, socket_enabled):
    """Local HTTPS fake AP (socket_enabled: the HA test plugin blocks sockets)."""
    import subprocess

    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=wax",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(cert, key)
    ap = FakeAP("good-pw")
    runner = web.AppRunner(ap.app())
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ctx)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield ap, f"127.0.0.1:{port}"
    await runner.cleanup()


@pytest.mark.parametrize("jar", ["default", "dummy"])
async def test_full_cycle(fake_ap, jar):
    ap, host = fake_ap
    kw = {"cookie_jar": aiohttp.DummyCookieJar()} if jar == "dummy" else {}
    async with aiohttp.ClientSession(**kw) as session:
        client = api.WaxApi(session, host, "good-pw", api.legacy_ssl_context())
        data = await client.fetch()
        assert (client.model, client.firmware) == ("WAX214", "2.1.1.3")
        assert len(data.clients) == 9 and data.lan_rx_bytes == 2062456125
        assert data.uptime_s == 5019022
        await client.fetch()
        assert ap.logins == 1  # session reused

        ap.tokens.clear()  # AP reboots / session expires
        await client.fetch()
        assert ap.logins == 2  # transparent re-login

        await client.logout()
        assert ap.logouts == 1 and not ap.tokens


async def test_bad_password_is_auth_error_and_single_try(fake_ap):
    ap, host = fake_ap
    async with aiohttp.ClientSession() as session:
        client = api.WaxApi(session, host, "wrong")
        with pytest.raises(api.WaxAuthError):
            await client.fetch()
        assert ap.logins == 0


async def test_unreachable(socket_enabled):
    async with aiohttp.ClientSession() as session:
        client = api.WaxApi(session, "127.0.0.1:1", "x")
        with pytest.raises(api.WaxError):
            await client.fetch()
