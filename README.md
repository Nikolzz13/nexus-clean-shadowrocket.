# NEXUS CLEAN — Shadowrocket

Compact VLESS + REALITY subscription for Shadowrocket, built from the public Au1rxx feed.

## Subscription URL

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/nexus-clean.txt

## Live status

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/status.json

## Automatic refresh

GitHub Actions refreshes the subscription hourly at minute 17 UTC. It can also be started manually from **Actions → Refresh NEXUS CLEAN subscription → Run workflow**. Your PC does not need to be online: the checks run on GitHub-hosted runners.

## Node selection and live checks

The workflow:
1. Downloads the public upstream V2Ray feed.
2. Filters VLESS + REALITY links with a public key and supported TCP transport.
3. Checks up to 40 candidates using the official sing-box core.
4. Starts each candidate as a local SOCKS proxy and makes an HTTPS request through it to a 204 endpoint (Google or Cloudflare).
5. Sorts passing nodes by measured HTTPS response time, removes duplicate host:port endpoints, and publishes up to 20 unique nodes.
6. Requires at least 3 unique working endpoints before replacing the previous subscription. If fewer pass, the previous list is preserved.
7. Publishes a small status JSON with the update time and aggregate test statistics. It contains no UUIDs, public keys, or subscription links.

A successful test confirms that the node connected from the GitHub Actions runner at test time. It does not guarantee availability from your ISP, country, or device, and the latency measured from GitHub is not your personal ping. Shadowrocket must refresh the subscription to receive changes; updating the list does not necessarily switch the currently selected node.

## Security

These are public third-party proxy servers. Their operators may be able to observe traffic metadata and, depending on the destination and TLS, other information. Do not use them for banking, sensitive accounts, or confidential traffic.

## Source

https://github.com/Au1rxx/free-vpn-subscriptions
