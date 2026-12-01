# NEXUS CLEAN — Shadowrocket

Multi-protocol subscription built from public community feeds and checked with sing-box.

## Subscription URL

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/nexus-clean.txt

## Live status

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/status.json

## Protocols

The builder accepts VLESS, VMess, Hysteria2, Shadowsocks (SIP002), and Trojan share links from the Au1rxx feed. It parses them into sing-box outbounds, validates config syntax, and tests real HTTPS reachability for Telegram, YouTube, and Instagram or TikTok. Unsupported URI variants are skipped rather than rewritten into a different protocol.

The builder checks up to 600 candidates in parallel and publishes up to 60 passing unique endpoints. GitHub Actions refreshes hourly and can be run manually. The GitHub runner's latency is not the subscriber's latency. The final test must be done in Shadowrocket on the user's network; public nodes can expire or block some ISPs.

## Security

These are public third-party proxy servers. Do not use them for banking, sensitive accounts, or confidential traffic.

## Source

https://github.com/Au1rxx/free-vpn-subscriptions
