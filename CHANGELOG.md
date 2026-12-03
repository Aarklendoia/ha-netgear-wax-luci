# Changelog

## 0.1.3 — 2026-12-03

- Integration icon (`brand/icon.png`), shown in Home Assistant and HACS.
- Tests: the repository root is on the import path, so CI finds
  `custom_components`.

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
