#!/usr/bin/env python3
"""Build and actively test VLESS + REALITY nodes against real app endpoints."""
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
from statistics import median
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, unquote, urlsplit

SOURCES = {
    "au1rxx": "https://raw.githubusercontent.com/Au1rxx/free-vpn-subscriptions/main/output/v2ray-base64.txt",
    "morpheus_vless": "https://raw.githubusercontent.com/morpheusadam/v2ray-config/main/subs/bundles/vless.txt",
    "morpheus_reality": "https://raw.githubusercontent.com/morpheusadam/v2ray-config/main/subs/bundles/reality.txt",
}
OUTPUT = Path("public/nexus-clean.txt")
STATUS = Path("public/status.json")
MAX_OUTPUT = 20
MAX_CANDIDATES = 300
MAX_WORKERS = 10
MIN_HEALTHY = 1
SING_BOX = os.environ.get("SING_BOX", "sing-box")

# Test actual service domains through the proxy. DNS is resolved by the proxy
# because curl uses --socks5-hostname.
SERVICE_TARGETS = {
    "telegram": (
        "https://api.telegram.org/",
        "https://web.telegram.org/",
    ),
    "youtube": (
        "https://www.youtube.com/generate_204",
        "https://youtube.com/",
    ),
    "social": (
        "https://www.instagram.com/robots.txt",
        "https://www.tiktok.com/robots.txt",
    ),
}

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
        # Keep only the conservative VLESS/REALITY profile that Shadowrocket
        # handles consistently. Do not publish raw aliases, WS/gRPC variants,
        # unknown uTLS fingerprints, or unsupported flow modes.
        if network != "tcp":
            return None
        sni = get("sni", default=parsed.hostname)
        fingerprint = get("fp", default="chrome").lower()
        if fingerprint not in {"chrome", "firefox", "safari", "edge"}:
            return None
        short_id = get("sid", "shortid")
        flow = get("flow").lower()
        if flow not in ("", "xtls-rprx-vision"):
            return None
        if not sni or not short_id:
            return None
        if get("encryption", default="none").lower() != "none":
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
        return {"outbound": outbound, "host": parsed.hostname, "port": parsed.port}
    except (ValueError, TypeError):
        return None

def reserve_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])

def probe_url(url: str, port: int) -> float | None:
    try:
        result = subprocess.run(
            [
                "curl", "-sS", "-L", "-o", "/dev/null",
                "--socks5-hostname", f"127.0.0.1:{port}",
                "--connect-timeout", "3", "--max-time", "5",
                "-w", "%{http_code} %{time_total}", url,
            ],
            capture_output=True, text=True, timeout=6,
        )
        parts = result.stdout.strip().split()
        if result.returncode != 0 or len(parts) != 2:
            return None
        code = int(parts[0])
        # Only successful HTTP responses count. A 4xx response is not proof
        # that the target app endpoint is usable through this proxy.
        if 200 <= code < 400:
            return float(parts[1]) * 1000.0
    except (subprocess.TimeoutExpired, ValueError, OSError):
        pass
    return None

def probe_node(node: dict) -> dict | None:
    local_port = reserve_port()
    config = {
        "log": {"level": "error"},
        "inbounds": [{
            "type": "socks",
            "tag": "test-in",
            "listen": "127.0.0.1",
            "listen_port": local_port,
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
                        with socket.create_connection(("127.0.0.1", local_port), timeout=0.2):
                            ready = True
                            break
                    except OSError:
                        time.sleep(0.1)
                if not ready:
                    return None

                service_times: dict[str, float] = {}
                for service, urls in SERVICE_TARGETS.items():
                    for url in urls:
                        elapsed = probe_url(url, local_port)
                        if elapsed is not None:
                            service_times[service] = elapsed
                            break
                # Require reachability of Telegram, YouTube and at least one
                # Instagram/TikTok endpoint; a generic 204 alone is not enough.
                if not all(key in service_times for key in ("telegram", "youtube", "social")):
                    return None
                return {
                    "score_ms": round(median(service_times.values()), 1),
                    "service_times": service_times,
                }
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
    feeds: dict[str, list[str]] = {}
    source_errors: dict[str, str] = {}
    for source_name, source_url in SOURCES.items():
        try:
            request = urllib.request.Request(source_url, headers={"User-Agent": "NEXUS-CLEAN/3.0"})
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = response.read()
            decoded = decode_feed(raw)
            lines = []
            for line in decoded.splitlines():
                uri = line.strip().strip('"').strip("'")
                if uri.startswith("ss://") and "security=reality" in uri.lower() and re.search(r"[?&]pbk=[^&]+", uri, re.I):
                    uri = "vless://" + uri[len("ss://"):]
                if uri.startswith("vless://"):
                    lines.append(uri)
            feeds[source_name] = lines
            print(f"Source {source_name}: {len(lines)} VLESS/REALITY candidates")
        except Exception as exc:
            source_errors[source_name] = type(exc).__name__ + ": " + str(exc)[:180]
            print(f"Source {source_name}: unavailable ({source_errors[source_name]})")

    merged: list[tuple[str, str]] = []
    max_len = max((len(items) for items in feeds.values()), default=0)
    for index in range(max_len):
        for source_name, items in feeds.items():
            if index < len(items):
                merged.append((source_name, items[index]))

    seen: set[str] = set()
    seen_endpoints: set[tuple[str, int]] = set()
    candidates: list[tuple[str, dict]] = []
    source_candidate_counts = {name: 0 for name in SOURCES}
    for source_name, uri in merged:
        if uri in seen:
            continue
        seen.add(uri)
        node = parse_node(uri)
        if node:
            endpoint = (node["host"].lower(), node["port"])
            if endpoint in seen_endpoints:
                continue
            seen_endpoints.add(endpoint)
            candidates.append((uri, node))
            source_candidate_counts[source_name] += 1
        if len(candidates) >= MAX_CANDIDATES:
            break

    print(f"Candidates: {len(candidates)}; checking Telegram, YouTube, Instagram/TikTok over HTTPS.")
    healthy: list[tuple[float, str, str, int, dict]] = []
    service_passes = {key: 0 for key in SERVICE_TARGETS}
    results: dict[int, dict | None] = {}
    # Parallel probing reduces refresh time without flooding free endpoints.
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(probe_node, node): index
                   for index, (_uri, node) in enumerate(candidates)}
        completed = 0
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception:
                results[index] = None
            completed += 1
            if completed % 10 == 0 or completed == len(candidates):
                print(f"Probe progress: {completed}/{len(candidates)}")

    for index, (uri, node) in enumerate(candidates, 1):
        result = results.get(index - 1)
        if result is not None:
            times = result["service_times"]
            for service in times:
                service_passes[service] += 1
            healthy.append((result["score_ms"], uri, node["host"], node["port"], times))
            summary = ", ".join(f"{key} {value:.0f}ms" for key, value in times.items())
            print(f"[{index}/{len(candidates)}] PASS {node['host']}:{node['port']} ? {summary}")
        else:
            print(f"[{index}/{len(candidates)}] FAIL {node['host']}:{node['port']} ? app checks incomplete")

    healthy.sort(key=lambda item: item[0])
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
        print(f"No usable node passed all strict app checks; preserving previous subscription.")
        return 0

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    encoded = base64.b64encode(
        ("\n".join(item[1] for item in selected_items) + "\n").encode()
    ).decode() + "\n"
    OUTPUT.write_text(encoded, encoding="ascii")

    scores = [item[0] for item in selected_items]
    status = {
        "project": "NEXUS CLEAN",
        "updated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_candidates": len(candidates),
        "sources": {name: {"fetched_vless_lines": len(feeds.get(name, [])),
                           "unique_valid_candidates": source_candidate_counts.get(name, 0)}
                    for name in SOURCES},
        "source_errors": source_errors,
        "nodes_passed_all_app_checks": len(healthy),
        "published_unique_nodes": len(selected_items),
        "service_pass_counts": service_passes,
        "median_app_probe_ms_from_github_runner": round(median(scores)),
        "checks": ["Telegram", "YouTube", "Instagram or TikTok"],
        "note": "Only HTTP 2xx/3xx responses count. Latency is measured from GitHub Actions, not the subscriber device; iPhone connectivity must still be verified in Shadowrocket.",
        "client_validation_required": True,
        "probe_workers": MAX_WORKERS,
        "probe_method": "parallel sing-box tunnel plus successful HTTPS 2xx/3xx checks for Telegram, YouTube and Instagram/TikTok",
    }
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Published {len(selected_items)} unique app-tested nodes; median probe {median(scores):.0f} ms.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
