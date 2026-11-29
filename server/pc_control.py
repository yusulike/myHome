#!/usr/bin/env python3
"""Windows PC Remote Control client (Wake-on-LAN + Rust pc-agent HTTP REST API)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_PC_PORT = 8766


def _detect_local_ip(target_hint: str = "") -> str:
    probe_target = target_hint if (target_hint and re.match(r"^\d+\.\d+\.\d+\.\d+$", target_hint)) else "8.8.8.8"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((probe_target, 80))
            return sock.getsockname()[0]
    except OSError:
        return ""


def _lookup_arp_mac(ip: str) -> str:
    """로컬 ARP 테이블에서 IP에 해당하는 MAC 주소를 조회합니다 (Linux /proc/net/arp, Windows arp -a)."""
    proc_arp = Path("/proc/net/arp")
    if proc_arp.exists():
        try:
            for line in proc_arp.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4 and parts[0] == ip and parts[3] != "00:00:00:00:00:00":
                    return parts[3].upper().replace(":", "-")
        except Exception:
            pass
    if os.name == "nt":
        try:
            res = subprocess.run(
                ["arp", "-a", ip],
                capture_output=True,
                text=True,
                timeout=1.5,
                encoding="utf-8",
                errors="ignore",
            )
            m = re.search(r"([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})", res.stdout)
            if m:
                return m.group(1).upper()
        except Exception:
            pass
    return ""


def _probe_pc_agent(ip: str, port: int, timeout: float) -> dict[str, Any] | None:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            pass
    except OSError:
        return None

    url = f"http://{ip}:{port}/api/health"
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=max(timeout, 0.8)) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if not data.get("ok") or data.get("service") != "myhome-pc-agent":
                return None
            return {
                "host": ip,
                "port": port,
                "mac": _lookup_arp_mac(ip),
                "version": str(data.get("version") or ""),
                "service": "myhome-pc-agent",
            }
    except Exception:
        return None


def discover_pc_agents(
    port: int = DEFAULT_PC_PORT,
    host_hint: str = "",
    timeout: float = 0.35,
) -> list[dict[str, Any]]:
    """같은 LAN /24 서브넷에서 myhome-pc-agent(:8766)를 고속 탐색하고 ARP 테이블에서 MAC 주소를 추출합니다."""
    base_ip = host_hint.strip() if re.match(r"^\d+\.\d+\.\d+\.\d+$", (host_hint or "").strip()) else _detect_local_ip()
    if not base_ip or not re.match(r"^\d+\.\d+\.\d+\.\d+$", base_ip):
        return []

    prefix = ".".join(base_ip.split(".")[:3])
    candidates = [f"{prefix}.{i}" for i in range(1, 255)]
    results: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=64) as pool:
        futs = [pool.submit(_probe_pc_agent, ip, int(port), timeout) for ip in candidates]
        for fut in as_completed(futs):
            item = fut.result()
            if item:
                results.append(item)

    return sorted(results, key=lambda d: tuple(int(p) for p in d["host"].split(".")))


def normalize_mac(mac: str) -> str:
    cleaned = re.sub(r"[^0-9a-fA-F]", "", (mac or "").strip())
    if len(cleaned) != 12:
        raise ValueError("올바른 MAC 주소 형식이 아닙니다. (예: AA-BB-CC-DD-EE-FF)")
    pairs = [cleaned[i : i + 2].upper() for i in range(0, 12, 2)]
    return ":".join(pairs)


def send_wol(mac: str, host_hint: str = "", port: int = 9) -> dict[str, Any]:
    norm = normalize_mac(mac)
    mac_bytes = bytes.fromhex(norm.replace(":", ""))
    packet = b"\xff" * 6 + mac_bytes * 16

    targets = ["255.255.255.255"]
    if host_hint and re.match(r"^\d+\.\d+\.\d+\.\d+$", host_hint.strip()):
        parts = host_hint.strip().split(".")
        subnet_bcast = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
        if subnet_bcast not in targets:
            targets.append(subnet_bcast)

    sent_to: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for target in targets:
            try:
                sock.sendto(packet, (target, port))
                sent_to.append(f"{target}:{port}")
            except OSError:
                pass

    if not sent_to:
        raise RuntimeError("Wake-on-LAN 매직 패킷 전송에 실패했습니다.")

    return {
        "ok": True,
        "mac": norm,
        "targets": sent_to,
        "message": f"Wake-on-LAN 패킷을 전송했습니다 ({norm}).",
    }


class PCController:
    def __init__(
        self,
        host: str = "",
        port: int = DEFAULT_PC_PORT,
        mac: str = "",
        token: str = "",
    ):
        self.host = (host or "").strip()
        self.port = int(port or DEFAULT_PC_PORT)
        self.mac = (mac or "").strip()
        self.token = (token or "").strip()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def configure(
        self,
        host: str | None = None,
        port: int | None = None,
        mac: str | None = None,
        token: str | None = None,
    ) -> None:
        if host is not None:
            self.host = host.strip()
        if port is not None:
            self.port = int(port)
        if mac is not None:
            self.mac = mac.strip()
        if token is not None and token.strip() != "":
            self.token = token.strip()

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        timeout: float = 2.5,
    ) -> dict[str, Any]:
        if not self.host:
            raise RuntimeError("PC IP 주소가 설정되지 않았습니다.")
        if not self.token:
            raise RuntimeError("PC 에이전트 인증 토큰이 설정되지 않았습니다.")

        url = f"{self.base_url}{path}"
        data = None
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {"ok": True}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                err_obj = json.loads(raw)
                msg = err_obj.get("error") or raw or f"HTTP {exc.code}"
            except Exception:
                msg = raw or f"HTTP {exc.code}"
            raise RuntimeError(f"PC 에이전트 오류 ({exc.code}): {msg}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"PC 에이전트에 연결할 수 없습니다 ({self.host}:{self.port}): {exc.reason}") from exc
        except TimeoutError as exc:
            raise RuntimeError(f"PC 에이전트 응답 시간 초과 ({self.host}:{self.port})") from exc

    def status(self) -> dict[str, Any]:
        base = {
            "host": self.host,
            "port": self.port,
            "mac": self.mac,
            "token_set": bool(self.token),
        }
        if not self.host:
            return {"ok": True, "online": False, "error": "PC IP 미설정", **base}
        if not self.token:
            return {"ok": True, "online": False, "error": "PC 인증 토큰 미설정", **base}
        try:
            res = self._request("GET", "/api/status", timeout=2.0)
            return {**base, **res, "online": True}
        except Exception as exc:
            return {"ok": True, "online": False, "error": str(exc), **base}

    def wol(self) -> dict[str, Any]:
        if not self.mac:
            raise RuntimeError("Wake-on-LAN을 위한 PC MAC 주소가 설정되지 않았습니다.")
        return send_wol(self.mac, host_hint=self.host)

    def power(self, action: str) -> dict[str, Any]:
        return self._request("POST", "/api/power", {"action": action}, timeout=3.0)

    def volume(self, level: int | None = None, action: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {"level": int(level)} if level is not None else {"action": action}
        return self._request("POST", "/api/volume", payload, timeout=2.5)

    def media(self, action: str) -> dict[str, Any]:
        return self._request("POST", "/api/media", {"action": action}, timeout=2.5)

    def open_url(self, url: str) -> dict[str, Any]:
        return self._request("POST", "/api/util/url", {"url": url}, timeout=3.0)

    def launch_app(self, preset: str) -> dict[str, Any]:
        return self._request("POST", "/api/util/app", {"preset": preset}, timeout=3.0)

    def send_clipboard(self, text: str) -> dict[str, Any]:
        return self._request("POST", "/api/util/clipboard", {"text": text}, timeout=2.5)

    def mouse(
        self,
        action: str,
        dx: int = 0,
        dy: int = 0,
        button: str = "left",
        delta: int = 0,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"action": action}
        if dx:
            payload["dx"] = int(dx)
        if dy:
            payload["dy"] = int(dy)
        if button:
            payload["button"] = button
        if delta:
            payload["delta"] = int(delta)
        return self._request("POST", "/api/input/mouse", payload, timeout=1.5)

    def key(self, key: str, modifiers: list[str] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"key": key}
        if modifiers:
            payload["modifiers"] = [str(m) for m in modifiers if str(m).strip()]
        return self._request("POST", "/api/input/key", payload, timeout=2.0)

    def type_text(self, text: str, enter: bool = False) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/input/text",
            {"text": text, "enter": bool(enter)},
            timeout=3.0,
        )
