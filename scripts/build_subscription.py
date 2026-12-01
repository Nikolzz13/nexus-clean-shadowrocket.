#!/usr/bin/env python3
"""Build and actively test VLESS + REALITY nodes with sing-box."""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

SOURCE = "https://github.com/Au1rxx/free-vpn-subscriptions/raw/main/output/v2ray-base64.txt"
OUTPUT = Path("public/nexus-clean.txt")
STATUS = Path("public/status.json")
MAX_OUTPUT = 20
MAX_CANDIDATES = 40
MIN_HEALTHY = 3
SING_BOX = os.environ.get("SING_BOX", "sing-box")
PROBE_URLS = (
    "https://www.gstatic.com/generate_204",
    "https://cp.cloudflare.com/generate_204",
)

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

def parse_node(uri: str) -> dict | None:
    try:
        parsed = urlsplit(uri)
        if parsed.scheme.lower() != "vless" or not parsed.hostname or not parsed.port:
            return None
        uuid = unquote(parsed.username or "")
        params = parse_qs(parsed.query)
        def get(*keys: str, default: str = "") -> str:
            for key in keys:
                values = params.get(key)
                if values and values[0]:
                    return unquote(values[0])
            return default

        if not uuid or get("security").lower() != "reality":
            return None
        public_key = get("pbk", "publickey")
        if not public_key:
            return None
        network = get("type", default="tcp").lower()
        if network not in ("tcp", "raw", ""):
            return None
        sni = get("sni", default=parsed.hostname)
        fingerprint = get("fp", default="chrome")
        short_id = get("sid", "shortid")
        flow = get("flow")
        if not sni:
            return None
        outbound = {
            "type": "vless",
            "tag": "proxy",
            "server": parsed.hostname,
            "server_port": parsed.port,
            "uuid": uuid,
            "tls": {
                "enabled": True,
                "server_name": sni,
                "utls": {"enabled": True, "fingerprint": fingerprint},
                "reality": {
                    "enabled": True,
                    "public_key": public_key,
                    "short_id": short_id,
                },
            },
        }
        if flow:
            outbound["flow"] = flow
        return {
            "outbound": outbound,
            "host": parsed.hostname,
            "port": parsed.port,
            "name": unquote(parsed.fragment or ""),
        }
    except (ValueError, TypeError):
        return None

def reserve_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])

def probe_node(node: dict) -> float | None:
    port = reserve_port()
    config = {
        "log": {"level": "error"},
        "inbounds": [{
            "type": "socks",
            "tag": "test-in",
            "listen": "127.0.0.1",
            "listen_port": port,
        }],
        "outbounds": [node["outbound"]],
    }
    with tempfile.TemporaryDirectory(prefix="nexus-check-") as temp_dir:
        config_path = Path(temp_dir) / "config.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        try:
            check = subprocess.run(
                [SING_BOX, "check", "-c", str(config_path)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8,
            )
            if check.returncode != 0:
                return None
            process = subprocess.Popen(
                [SING_BOX, "run", "-c", str(config_path)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                deadline = time.monotonic() + 2.0
                ready = False
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        return None
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            ready = True
                            break
                    except OSError:
                        time.sleep(0.1)
                if not ready:
                    return None

                for url in PROBE_URLS:
                    try:
                        result = subprocess.run(
                            [
                                "curl", "-sS", "-o", "/dev/null",
                                "--socks5-hostname", f"127.0.0.1:{port}",
                                "--connect-timeout", "4", "--max-time", "7",
                                "-w", "%{http_code} %{time_total}", url,
                            ],
                            capture_output=True, text=True, timeout=8,
                        )
                        parts = result.stdout.strip().split()
                        if result.returncode == 0 and len(parts) == 2 and parts[0] in ("200", "204"):
                            return float(parts[1]) * 1000.0
                    except (subprocess.TimeoutExpired, ValueError):
                        continue
                return None
            finally:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            return None

def main() -> int:
    if subprocess.run([SING_BOX, "version"], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode != 0:
        print("sing-box is not installed.", file=sys.stderr)
        return 2
    request = urllib.request.Request(SOURCE, headers={"User-Agent": "NEXUS-CLEAN/2.1"})
    with urllib.request.urlopen(request, timeout=45) as response:
        feed = decode_feed(response.read())

    seen: set[str] = set()
    candidates: list[tuple[str, dict]] = []
    for line in feed.splitlines():
        uri = line.strip().strip('"').strip("'")
        if not uri.startswith("vless://") or uri in seen:
            continue
        seen.add(uri)
        node = parse_node(uri)
        if node:
            candidates.append((uri, node))
        if len(candidates) >= MAX_CANDIDATES:
            break

    print(f"Candidates: {len(candidates)}; active checks: sing-box + HTTPS CONNECT.")
    healthy: list[tuple[float, str, str, int]] = []
    for index, (uri, node) in enumerate(candidates, 1):
        latency = probe_node(node)
        if latency is not None:
            healthy.append((latency, uri, node["host"], node["port"]))
            print(f"[{index}/{len(candidates)}] OK {node['host']}:{node['port']} — {latency:.0f} ms")
        else:
            print(f"[{index}/{len(candidates)}] FAIL {node['host']}:{node['port']}")

    healthy.sort(key=lambda item: item[0])
    # Keep only the fastest configuration for each unique endpoint (host:port).
    selected_items = []
    used_endpoints: set[tuple[str, int]] = set()
    for item in healthy:
        endpoint = (item[2].lower(), item[3])
        if endpoint in used_endpoints:
            continue
        used_endpoints.add(endpoint)
        selected_items.append(item)
        if len(selected_items) >= MAX_OUTPUT:
            break

    if len(selected_items) < MIN_HEALTHY:
        print(f"Only {len(selected_items)} unique healthy endpoints; preserving previous subscription.")
        return 0

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    encoded = base64.b64encode(
        ("\n".join(item[1] for item in selected_items) + "\n").encode()
    ).decode() + "\n"
    OUTPUT.write_text(encoded, encoding="ascii")

    latencies = [item[0] for item in selected_items]
    status = {
        "project": "NEXUS CLEAN",
        "updated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_candidates": len(candidates),
        "https_passed": len(healthy),
        "unique_endpoints": len(used_endpoints),
        "published_nodes": len(selected_items),
        "latency_ms_from_github_runner": {
            "min": round(min(latencies)),
            "max": round(max(latencies)),
            "median": round(sorted(latencies)[len(latencies) // 2]),
        },
        "check": "sing-box outbound + HTTPS 204 probe",
        "note": "Latency is measured from GitHub Actions, not from the subscriber device.",
    }
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Published {len(selected_items)} unique live nodes; "
          f"latency range {min(latencies):.0f}-{max(latencies):.0f} ms.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
