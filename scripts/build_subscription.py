#!/usr/bin/env python3
"""Build and actively test multi-protocol Shadowrocket nodes."""
from __future__ import annotations

import base64
import urllib.parse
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
    "nodesradar": "https://radarhub.top/v2ray.txt",
    "morpheus_best": "https://raw.githubusercontent.com/morpheusadam/v2ray-config/main/subs/bundles/best.txt",
    "morpheus_reality": "https://raw.githubusercontent.com/morpheusadam/v2ray-config/main/subs/bundles/reality.txt",
    "morpheus_hysteria2": "https://raw.githubusercontent.com/morpheusadam/v2ray-config/main/subs/bundles/hysteria2.txt",
}
OUTPUT = Path("public/nexus-clean.txt")
STATUS = Path("public/status.json")
MAX_OUTPUT = 4
MAX_CANDIDATES = 2500
MAX_DEEP_TESTS = 120
QUICK_WORKERS = 60
MAX_WORKERS = 12
MIN_HEALTHY = 1

# Do not pin old nodes: a node working on one Wi-Fi may be unreachable on other networks.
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
    """Parse common Shadowrocket share links into sing-box test outbounds."""
    try:
        parsed = urlsplit(uri)
        scheme = parsed.scheme.lower()
        if scheme == "vmess":
            token = uri.split("://",1)[1].split("#",1)[0]
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token)%4))
            obj = json.loads(raw.decode("utf-8"))
            host = obj.get("add", "")
            port = int(obj.get("port", 0))
        else:
            host = parsed.hostname
            port = parsed.port
        if not host or not port:
            return None
        q = parse_qs(parsed.query)
        def get(*keys: str, default: str = "") -> str:
            for key in keys:
                vals = q.get(key)
                if vals and vals[0] != "":
                    return unquote(vals[0])
            return default
        name = unquote(parsed.fragment)[:80]
        outbound: dict = {"tag": "proxy", "server": host, "server_port": port}
        if scheme == "vless":
            uid = unquote(parsed.username or "")
            if not uid: return None
            outbound.update(type="vless", uuid=uid)
            security = get("security", default="none").lower()
            if security in ("tls", "reality"):
                tls = {"enabled": True, "server_name": get("sni", "serverName", default=host)}
                fp = get("fp", default="chrome").lower()
                if fp in {"chrome", "firefox", "safari", "edge", "random"}:
                    tls["utls"] = {"enabled": True, "fingerprint": fp}
                if security == "reality":
                    pbk, sid = get("pbk", "publickey"), get("sid", "shortid")
                    if not pbk or sid == "": return None
                    tls["reality"] = {"enabled": True, "public_key": pbk, "short_id": sid}
                if get("allowInsecure") == "1": tls["insecure"] = True
                outbound["tls"] = tls
            elif security not in ("none", ""):
                return None
            flow = get("flow").lower()
            if flow:
                if flow != "xtls-rprx-vision" or get("type", default="tcp") != "tcp": return None
                outbound["flow"] = flow
            net = get("type", default="tcp").lower()
            if net == "ws":
                outbound["transport"] = {"type":"ws", "path":get("path", default="/"), "headers":({"Host":get("host")} if get("host") else {})}
            elif net == "grpc":
                outbound["transport"] = {"type":"grpc", "service_name":get("serviceName", "service_name")}
            elif net == "httpupgrade":
                outbound["transport"] = {"type":"httpupgrade", "path":get("path", default="/"), "host":get("host")}
            elif net not in ("tcp", "raw", ""):
                return None
        elif scheme == "vmess":
            outbound.update(type="vmess", uuid=obj.get("id", ""), security=obj.get("scy", obj.get("security", "auto")), alter_id=int(obj.get("aid",0) or 0))
            if not outbound["uuid"]: return None
            tlsmode = str(obj.get("tls", "")).lower()
            if tlsmode in ("tls", "true", "1"):
                tls={"enabled":True,"server_name":obj.get("sni") or obj.get("host") or host}
                fp=obj.get("fp")
                if fp: tls["utls"]={"enabled":True,"fingerprint":fp}
                outbound["tls"]=tls
            net=str(obj.get("net", "tcp")).lower()
            if net == "ws":
                headers={"Host":obj.get("host")} if obj.get("host") else {}
                outbound["transport"]={"type":"ws","path":obj.get("path") or "/","headers":headers}
            elif net == "grpc": outbound["transport"]={"type":"grpc","service_name":obj.get("path","")}
            elif net == "httpupgrade":
                outbound["transport"]={"type":"httpupgrade","path":obj.get("path") or "/","host":obj.get("host") or ""}
            elif net not in ("tcp", "http", "h2", ""):
                return None
        elif scheme in ("hy2", "hysteria2"):
            password=unquote(parsed.username or "")
            if not password: return None
            outbound.update(type="hysteria2", password=password)
            tls={"enabled":True,"server_name":get("sni",default=host)}
            if get("insecure") in ("1","true"): tls["insecure"]=True
            alpn=get("alpn")
            if alpn: tls["alpn"]=[x for x in alpn.split(",") if x]
            outbound["tls"]=tls
            obfs=get("obfs")
            if obfs: outbound["obfs"]={"type":obfs,"password":get("obfs-password", "obfs_password")}
        elif scheme == "trojan":
            password=unquote(parsed.username or "")
            if not password: return None
            outbound.update(type="trojan", password=password, tls={"enabled":True,"server_name":get("sni", "peer", default=host)})
            if get("allowInsecure") == "1": outbound["tls"]["insecure"]=True
            net=get("type",default="tcp").lower()
            if net == "ws": outbound["transport"]={"type":"ws","path":get("path",default="/"),"headers":({"Host":get("host")} if get("host") else {})}
            elif net == "grpc": outbound["transport"]={"type":"grpc","service_name":get("serviceName")}
            elif net not in ("tcp", ""):
                return None
        elif scheme == "ss":
            userinfo=parsed.netloc.rsplit("@",1)[0]
            if ":" in userinfo:
                decoded=unquote(userinfo)
            else:
                decoded=base64.urlsafe_b64decode(userinfo + "=" * (-len(userinfo)%4)).decode("utf-8")
            if ":" not in decoded: return None
            method,password=decoded.split(":",1)
            if not method or not password: return None
            outbound.update(type="shadowsocks", method=method, password=password)
            plugin=get("plugin")
            if plugin: return None
        else:
            return None
        return {"outbound": outbound, "host": host, "port": port, "protocol": outbound["type"], "name": name}
    except (ValueError, TypeError, KeyError, UnicodeDecodeError, json.JSONDecodeError):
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

def quick_reachability(node: dict) -> bool:
    """Cheap first-stage filter: TCP handshake only; UDP-based Hysteria2 is deferred."""
    if node.get("protocol") == "hysteria2":
        return True
    try:
        with socket.create_connection((node["host"], node["port"]), timeout=1.2):
            return True
    except OSError:
        return False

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
                if uri.split("://", 1)[0].lower() in {"vless", "vmess", "hy2", "hysteria2", "ss", "trojan"}:
                    lines.append(uri)
            feeds[source_name] = lines
            print(f"Source {source_name}: {len(lines)} supported-protocol links")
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
    # Scan the complete fetched feed before applying the cap. The feed order
    # is not a quality signal; prioritize the subscriber-proven HTTPUpgrade
    # transport so it is not accidentally excluded by the first 600 entries.
    candidates.sort(key=lambda item: (
        0 if item[1].get("outbound", {}).get("transport", {}).get("type") == "httpupgrade" else 1,
        0 if item[1].get("protocol") == "vless" and not item[1].get("outbound", {}).get("flow") else 1,
    ))
    candidates = candidates[:MAX_CANDIDATES]
    transport_candidate_counts = {}
    for _uri, node in candidates:
        transport = node.get("outbound", {}).get("transport", {}).get("type", "tcp")
        transport_candidate_counts[transport] = transport_candidate_counts.get(transport, 0) + 1

    print(f"Stage 1: quick TCP reachability filter for {len(candidates)} candidates.")
    reachable: list[tuple[str, dict]] = []
    with ThreadPoolExecutor(max_workers=QUICK_WORKERS) as pool:
        futures = {pool.submit(quick_reachability, node): (uri, node)
                   for uri, node in candidates}
        checked = 0
        for future in as_completed(futures):
            uri, node = futures[future]
            try:
                if future.result():
                    reachable.append((uri, node))
            except Exception:
                pass
            checked += 1
            if checked % 100 == 0 or checked == len(candidates):
                print(f"Quick filter: {checked}/{len(candidates)}; reachable {len(reachable)}")
    # Hysteria2 is UDP-based, so a TCP handshake is not a valid filter for it.
    # Keep a bounded sample for the full sing-box test and prioritize VLESS HTTPUpgrade.
    reachable.sort(key=lambda item: (
        0 if item[1].get("protocol") == "vless" and item[1].get("outbound", {}).get("transport", {}).get("type") == "httpupgrade" else 1,
        0 if item[1].get("protocol") == "hysteria2" else 1,
    ))
    candidates_to_probe = reachable[:MAX_DEEP_TESTS]
    print(f"Stage 2: full app checks on {len(candidates_to_probe)} quick-filtered candidates.")
    healthy: list[tuple[float, str, str, int, dict]] = []
    service_passes = {key: 0 for key in SERVICE_TARGETS}
    results: dict[int, dict | None] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(probe_node, node): index
                   for index, (_uri, node) in enumerate(candidates_to_probe)}
        completed = 0
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception:
                results[index] = None
            completed += 1
            if completed % 10 == 0 or completed == len(candidates_to_probe):
                print(f"Full app checks: {completed}/{len(candidates_to_probe)}")

    for index, (uri, node) in enumerate(candidates_to_probe, 1):
        result = results.get(index - 1)
        if result is not None:
            times = result["service_times"]
            for service in times:
                service_passes[service] += 1
            healthy.append((result["score_ms"], uri, node["host"], node["port"], {**times, "protocol": node.get("protocol", "unknown"), "name": node.get("name", ""), "transport": node.get("outbound", {}).get("transport", {}).get("type", "tcp")}))
            summary = ", ".join(f"{key} {value:.0f}ms" for key, value in times.items())
            print(f"[{index}/{len(candidates)}] PASS {node['host']}:{node['port']} ? {summary}")
        else:
            print(f"[{index}/{len(candidates)}] FAIL {node['host']}:{node['port']} ? app checks incomplete")

    # Rank by measured runner latency, while preferring protocol diversity and
    # distinct endpoints so one provider/protocol does not occupy every slot.
    # Prefer HTTPUpgrade transports: subscriber has confirmed this transport
    # works on mobile networks with another VLESS subscription. This is a
    # preference, not a claim that every such node works on every ISP.
    # Subscriber-confirmed mobile-compatible pattern: VLESS HTTPUpgrade.
    # Prefer these live-tested nodes; fill remaining slots with other passing endpoints.
    healthy.sort(key=lambda item: (
        0 if item[4].get("transport") == "httpupgrade" and item[4].get("protocol") == "vless" else 1,
        item[0],
    ))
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
        "quick_reachable_candidates": len(reachable),
        "full_app_test_candidates": len(candidates_to_probe),
        "sources": {name: {"fetched_supported_links": len(feeds.get(name, [])),
                           "unique_valid_candidates": source_candidate_counts.get(name, 0)}
                    for name in SOURCES},
        "protocol_counts": {proto: sum(1 for item in selected_items if item[4].get("protocol") == proto) for proto in ("vless", "vmess", "hysteria2", "shadowsocks", "trojan")},
        "source_errors": source_errors,
        "candidate_transport_counts": transport_candidate_counts,
        "passed_transport_counts": {transport: sum(1 for item in healthy if item[4].get("transport", "tcp") == transport) for transport in sorted({item[4].get("transport", "tcp") for item in healthy})},
        "nodes_passed_all_app_checks": len(healthy),
        "published_unique_nodes": len(selected_items),
        "selection_policy": "up to four nodes; prefer live-tested VLESS HTTPUpgrade endpoints, then fastest passing distinct endpoints",
        "service_pass_counts": service_passes,
        "median_app_probe_ms_from_github_runner": round(median(scores)),
        "checks": ["Telegram", "YouTube", "Instagram or TikTok"],
        "note": "Only HTTP 2xx/3xx responses count. Latency is measured from GitHub Actions, not the subscriber device; iPhone connectivity must still be verified in Shadowrocket.",
        "client_validation_required": True,
        "probe_workers": MAX_WORKERS,
        "quick_filter_workers": QUICK_WORKERS,
        "probe_method": "stage 1 TCP reachability filter (UDP Hysteria2 deferred), then stage 2 parallel sing-box tunnels and HTTPS 2xx/3xx checks for Telegram, YouTube and Instagram/TikTok",
    }
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Published {len(selected_items)} unique app-tested nodes; median probe {median(scores):.0f} ms.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
