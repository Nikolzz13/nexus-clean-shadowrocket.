# NEXUS CLEAN — Shadowrocket

Compact VLESS + REALITY subscription for Shadowrocket, built from the public Au1rxx feed.

## Subscription URL

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/nexus-clean.txt

## Automatic refresh

GitHub Actions refreshes the subscription hourly at minute 17 UTC. It can also be started manually from **Actions → Refresh NEXUS CLEAN subscription → Run workflow**.

## Node selection and live checks

The workflow:
1. Downloads the public upstream V2Ray feed.
2. Filters unique VLESS + REALITY links with a public key and supported TCP transport.
3. Checks up to 40 candidates using the official sing-box core.
4. Starts each candidate as a local SOCKS proxy and makes an HTTPS request through it to a 204 endpoint (Google or Cloudflare).
5. Keeps up to 20 nodes that pass the real connection test, sorted by measured HTTPS response time (fastest first).
6. Preserves the previous subscription if no candidate passes, avoiding an accidental empty subscription.

A successful test confirms that the node connected from the GitHub Actions runner at test time. It does not guarantee availability from your ISP, country, or device, and the latency measured from GitHub is not your personal ping. Shadowrocket should refresh the subscription periodically to receive changes.

## Security

These are public third-party proxy servers. Their operators may be able to observe traffic metadata and, depending on the destination and TLS, other information. Do not use them for banking, sensitive accounts, or confidential traffic.

## Source

https://github.com/Au1rxx/free-vpn-subscriptions
