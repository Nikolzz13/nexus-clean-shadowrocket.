#!/usr/bin/env python3
"""Build compact VLESS + REALITY feed. Upstream performs node checks."""
from __future__ import annotations
import base64, re, sys, urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

SOURCE = "https://github.com/Au1rxx/free-vpn-subscriptions/raw/main/output/v2ray-base64.txt"
OUTPUT = Path("public/nexus-clean.txt")
MAX_NODES = 20

def decode_feed(raw: bytes) -> str:
    text = raw.decode("utf-8-sig", errors="ignore").strip()
    compact = re.sub(r"\s+", "", text)
    try:
        decoded = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=False)
        candidate = decoded.decode("utf-8", errors="ignore")
        if "://" in candidate:
            return candidate
    except Exception:
        pass
    return text

def is_reality_vless(uri: str) -> bool:
    try:
        parsed = urlsplit(uri)
        if parsed.scheme.lower() != "vless" or not parsed.netloc:
            return False
        params = parse_qs(parsed.query)
        security = (params.get("security") or [""])[0].lower()
        public_key = (params.get("pbk") or params.get("publickey") or [""])[0]
        return security == "reality" and bool(public_key)
    except Exception:
        return False

def main() -> int:
    request = urllib.request.Request(SOURCE, headers={"User-Agent": "NEXUS-CLEAN/1.0"})
    with urllib.request.urlopen(request, timeout=45) as response:
        raw = response.read()
    feed = decode_feed(raw)
    seen, nodes = set(), []
    for line in feed.splitlines():
        value = line.strip().strip('"').strip("'")
        if not value.startswith("vless://") or value in seen or not is_reality_vless(value):
            continue
        seen.add(value)
        nodes.append(value)
        if len(nodes) >= MAX_NODES:
            break
    if not nodes:
        print("No qualifying Reality nodes; preserving previous output.")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(base64.b64encode(("\n".join(nodes) + "\n").encode()).decode() + "\n", encoding="ascii")
    print(f"Wrote {len(nodes)} unique VLESS Reality nodes.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
