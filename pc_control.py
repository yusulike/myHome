#!/usr/bin/env python3
"""Windows PC Remote Control client (Wake-on-LAN + Rust pc-agent HTTP REST API)."""

from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request
from typing import Any

DEFAULT_PC_PORT = 8766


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
