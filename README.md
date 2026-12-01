# NEXUS CLEAN вЂ” Shadowrocket

Compact VLESS + REALITY subscription for Shadowrocket, built from the public Au1rxx feed.

## Subscription URL

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/nexus-clean.txt

## Live status

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/status.json

## Automatic refresh

GitHub Actions refreshes the subscription hourly at minute 17 UTC. It can also be started manually from **Actions в†’ Refresh NEXUS CLEAN subscription в†’ Run workflow**. Checks run on GitHub-hosted runners; your PC does not need to be online.

## App-oriented node selection

The workflow:
1. Downloads the public upstream V2Ray feed.
2. Filters VLESS + REALITY links with a public key and supported TCP transport.
3. Checks up to 120 candidates with sing-box, using 10 parallel workers to shorten refresh time.
4. Routes HTTPS requests through each candidate to Telegram, YouTube, and Instagram or TikTok. DNS resolution for these checks is performed through the proxy.
5. Requires successful HTTP 2xx/3xx responses from all three service groups, removes duplicate host:port endpoints, and ranks passing nodes by median app-probe response time.
6. Publishes up to 20 unique nodes only when at least 1 passes all strict checks; otherwise the previous subscription is preserved.
7. Publishes aggregate status without UUIDs, public keys, or subscription links.

**Important limitations:** These are HTTPS reachability checks, not a guarantee that every feature inside each app works. GitHub runner latency is not your ping from your device or ISP. Actual latency and app access depend on your country, ISP, routing, Shadowrocket rules, and DNS configuration. Shadowrocket must refresh the subscription to receive changes; list refresh does not automatically switch the active node.

## Security

These are public third-party proxy servers. Their operators may be able to observe traffic metadata and, depending on the destination and TLS, other information. Do not use them for banking, sensitive accounts, or confidential traffic.

## Source

https://github.com/Au1rxx/free-vpn-subscriptions

