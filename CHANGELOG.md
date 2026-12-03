# Changelog

## [0.1.3](https://github.com/Aarklendoia/ha-netgear-wax-luci/compare/v0.1.2...v0.1.3) (2026-12-03)


### Bug Fixes

* ship the integration icon in a release published by release-please ([#2](https://github.com/Aarklendoia/ha-netgear-wax-luci/issues/2)) ([3b443e6](https://github.com/Aarklendoia/ha-netgear-wax-luci/commit/3b443e6aa3a91f729e7760ffe6c4681183444deb)), closes [#1](https://github.com/Aarklendoia/ha-netgear-wax-luci/issues/1)

## 0.1.2 — 2026-12-03

First version working against a real WAX214 (firmware 2.1.1.3).

- Session cookies (`sysauth`, `is_login`) handled by the client itself:
  aiohttp's jar drops cookies set by a bare IP address, and the AP sets
  `sysauth` with an unusual `path=/cgi-bin/luci/;stok=…`.
- Dedicated TLS context accepting the AP's old self-signed HTTPS server.
- Connection failures are logged with their cause.

## 0.1.0

- Initial release: clients per band, LAN traffic, radios, SSIDs, optional
  device trackers, re-auth flow, diagnostics.
