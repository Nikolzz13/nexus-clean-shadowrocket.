# NEXUS CLEAN — Shadowrocket

Compact VLESS + REALITY subscription built from the public Au1rxx feed.

## Subscription URL

After the first successful GitHub Actions run, add this URL to Shadowrocket:

https://raw.githubusercontent.com/Nikolzz13/nexus-clean-shadowrocket./main/public/nexus-clean.txt

## Updates

GitHub Actions refreshes the list hourly at minute 17. It can also be started
manually from **Actions → Refresh NEXUS CLEAN subscription → Run workflow**.

The builder keeps up to 20 unique VLESS + REALITY links containing a public
key. The upstream project performs its own availability checks before
publishing its feed. This repository filters that feed; it does not perform
an independent per-node latency or live connection test. A node may still
be unreachable from a particular network.

If no qualifying nodes are present, the previous output is preserved.

## Source

https://github.com/Au1rxx/free-vpn-subscriptions

## Security

These are public third-party proxy servers. Do not use them for banking,
sensitive accounts, or confidential traffic.
