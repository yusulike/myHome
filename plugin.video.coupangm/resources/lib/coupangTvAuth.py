# -*- coding: utf-8 -*-
"""CoupangPlay Android TV 기기연동(6자리 코드) 및 TV API 인증 모듈.

Kodi 내장 Python 3 표준 라이브러리(socket, ssl, hashlib, base64, struct)와
script.module.requests 만으로 동작하며, 외부 WebSocket 라이브러리가 필요 없습니다.
"""

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import time
import urllib.parse
import uuid

import requests

WS_URL = "wss://api.coupangstreaming.com/v1/public/authentication/device-link"
API_BASE = "https://api.coupangstreaming.com"
DISCOVER_BASE = "https://discover.coupangstreaming.com"
TV_API_KEY = "xYE3Z2xAjzZ7mb2BfTf9M2CumXMWgr39jCTCwAri"
TV_APP_VERSION = "1.76.3"
TV_USER_AGENT = "CoupangPlay/1.76.3 (AndroidTV; Android 11; SHIELD Android TV)"


class SimpleWSSClient:
    """최소 RFC 6455 WSS 클라이언트 (Python 표준 라이브러리 전용)."""

    def __init__(self):
        self._sock = None
        self._buf = bytearray()

    def connect(self, url, timeout=15):
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query

        raw = socket.create_connection((host, port), timeout=timeout)
        if parsed.scheme == "wss":
            ctx = ssl.create_default_context()
            self._sock = ctx.wrap_socket(raw, server_hostname=host)
        else:
            self._sock = raw

        self._sock.settimeout(timeout)
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            "GET {path} HTTP/1.1\r\n"
            "Host: {host}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "User-Agent: {ua}\r\n"
            "\r\n"
        ).format(path=path, host=host, key=ws_key, ua=TV_USER_AGENT)
        self._sock.sendall(req.encode("ascii"))

        header_end = -1
        while header_end == -1:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed by server")
            self._buf.extend(chunk)
            header_end = self._buf.find(b"\r\n\r\n")
            if len(self._buf) > 65536:
                raise ValueError("WebSocket handshake header too large")

        header_bytes = bytes(self._buf[:header_end])
        del self._buf[: header_end + 4]
        status_line = header_bytes.split(b"\r\n", 1)[0].decode("ascii", "ignore")
        if " 101 " not in status_line:
            raise ConnectionError("WebSocket handshake failed: " + status_line)

    def _recv_exact(self, n, first_timeout=None):
        if len(self._buf) >= n:
            out = bytes(self._buf[:n])
            del self._buf[:n]
            return out

        while len(self._buf) < n:
            if first_timeout is not None and len(self._buf) == 0:
                self._sock.settimeout(first_timeout)
            else:
                self._sock.settimeout(10.0)
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket closed")
            self._buf.extend(chunk)

        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send_frame(self, opcode, payload=b""):
        if not self._sock:
            return
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))

        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(payload[i] ^ mask[i & 3] for i in range(length))
        self._sock.sendall(bytes(header) + masked)

    def send_text(self, text):
        self.send_frame(0x1, text.encode("utf-8"))

    def send_pong(self, payload=b""):
        self.send_frame(0xA, payload)

    def recv_text(self, timeout=1.0):
        fragments = []
        while True:
            hdr = self._recv_exact(2, first_timeout=timeout if not fragments else None)
            b1, b2 = hdr[0], hdr[1]
            fin = (b1 & 0x80) != 0
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]

            mask_key = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length) if length > 0 else b""
            if mask_key:
                payload = bytes(payload[i] ^ mask_key[i & 3] for i in range(length))

            if opcode == 0x8:  # Close
                return None
            if opcode == 0x9:  # Ping
                self.send_pong(payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in (0x1, 0x0):  # Text or Continuation
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", "replace")

    def close(self):
        if self._sock:
            try:
                self.send_frame(0x8, b"")
            except Exception:
                pass
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None


def decode_jwt_payload(token):
    if not token or token.count(".") < 2:
        return {}
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part).decode("utf-8"))
    except Exception:
        return {}


class CoupangTvAuth:
    """CoupangPlay Android TV 세션·토큰·프로필 관리자."""

    def __init__(self, session_file="", device_file=""):
        self.session_file = session_file
        self.device_file = device_file
        self.session = {}
        self.load_session()

    def get_device_id(self):
        dev_id = self.session.get("deviceId") or ""
        if dev_id:
            return dev_id
        if self.device_file and os.path.isfile(self.device_file):
            try:
                with open(self.device_file, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    dev_id = data.get("device_id") or data.get("deviceId") or ""
            except Exception:
                dev_id = ""
        if not dev_id:
            dev_id = str(uuid.uuid4())
            if self.device_file:
                try:
                    os.makedirs(os.path.dirname(self.device_file), exist_ok=True)
                    with open(self.device_file, "w", encoding="utf-8") as fp:
                        json.dump({"device_id": dev_id}, fp, indent=4, ensure_ascii=False)
                except Exception:
                    pass
        self.session["deviceId"] = dev_id
        return dev_id

    def device_payload(self):
        return {
            "device": {
                "deviceId": self.get_device_id(),
                "model": "SHIELD Android TV",
                "name": "NVIDIA",
                "os": "Android",
                "osVersion": "11",
                "type": "androidtv",
            }
        }

    def load_session(self):
        if self.session_file and os.path.isfile(self.session_file):
            try:
                with open(self.session_file, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                if isinstance(data, dict):
                    self.session = data
                    return True
            except Exception:
                pass
        self.session = {}
        return False

    def save_session(self):
        if not self.session_file:
            return False
        try:
            parent = os.path.dirname(self.session_file)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self.session_file, "w", encoding="utf-8") as fp:
                json.dump(self.session, fp, indent=4, ensure_ascii=False)
            return True
        except Exception:
            return False

    def clear_session(self):
        self.session = {}
        if self.session_file and os.path.isfile(self.session_file):
            try:
                os.remove(self.session_file)
            except Exception:
                pass

    def has_session(self):
        return bool(self.session.get("accessToken"))

    def is_token_expired(self, margin_sec=300):
        exp = self.session.get("expiresAt") or 0
        if not exp:
            claims = decode_jwt_payload(self.session.get("accessToken") or "")
            exp = int(claims.get("exp") or 0)
            if exp:
                self.session["expiresAt"] = exp
        if not exp:
            return False
        return time.time() >= (exp - margin_sec)

    def build_headers(self, extra=None):
        headers = {
            "apikey": TV_API_KEY,
            "x-device-id": self.get_device_id(),
            "x-platform": "ANDROIDTV",
            "x-app-version": TV_APP_VERSION,
            "x-request-id": str(uuid.uuid4()),
            "Accept": "application/json",
            "Accept-Language": "ko-KR",
            "User-Agent": TV_USER_AGENT,
        }
        access_token = self.session.get("accessToken") or ""
        if access_token:
            headers["Authorization"] = "Bearer " + access_token
        core_token = self.session.get("coreAccessToken") or ""
        if core_token:
            headers["Authorization2"] = "Bearer " + core_token
        pc_id = self.session.get("pcId") or ""
        if pc_id:
            headers["x-pcid"] = str(pc_id)
        profile_id = self.session.get("profileId") or ""
        if profile_id:
            headers["x-profileid"] = str(profile_id)
            headers["x-profileId"] = str(profile_id)
            headers["x-profileType"] = "standard"
        if extra:
            for k, v in extra.items():
                headers[k] = v
        return headers

    def _apply_token_dict(self, token_data):
        if not isinstance(token_data, dict):
            return
        if token_data.get("accessToken"):
            self.session["accessToken"] = token_data["accessToken"]
        core = token_data.get("coreAccessToken") or token_data.get("coreToken")
        if core:
            self.session["coreAccessToken"] = core
        if token_data.get("refreshToken"):
            self.session["refreshToken"] = token_data["refreshToken"]
        if token_data.get("pcId"):
            self.session["pcId"] = str(token_data["pcId"])
        if token_data.get("deviceSignature"):
            self.session["deviceSignature"] = str(token_data["deviceSignature"])
        claims = decode_jwt_payload(self.session.get("accessToken") or "")
        if claims.get("exp"):
            self.session["expiresAt"] = int(claims["exp"])
        if claims.get("accountId") and not self.session.get("accountId"):
            self.session["accountId"] = str(claims["accountId"])

    def list_profiles(self):
        headers = self.build_headers()
        account_id = self.session.get("accountId") or ""
        profiles = []

        if not account_id:
            try:
                resp = requests.get(API_BASE + "/v2/accounts/me", headers=headers, timeout=15)
                if resp.status_code == 200:
                    body = resp.json()
                    data = body.get("data", body) if isinstance(body, dict) else {}
                    if isinstance(data, dict):
                        account_id = str(data.get("accountId") or data.get("id") or "")
                        if isinstance(data.get("profiles"), list):
                            profiles = data["profiles"]
            except Exception:
                pass
            if account_id:
                self.session["accountId"] = account_id

        if account_id and not profiles:
            try:
                resp = requests.get(
                    "{}/v1/accounts/{}/profiles".format(API_BASE, account_id),
                    headers=headers,
                    timeout=15,
                )
                if resp.status_code == 200:
                    body = resp.json()
                    items = body.get("data", body)
                    if isinstance(items, list):
                        profiles = items
            except Exception:
                pass

        return profiles

    def select_profile(self, profile_id, display_name="", kids_mode=False):
        if not profile_id:
            return False
        self.session["profileId"] = str(profile_id)
        self.session["profileName"] = str(display_name or "")
        self.session["kidsMode"] = bool(kids_mode)
        self.save_session()
        return True

    def fetch_profile(self, profile_index=0):
        profiles = self.list_profiles()
        if profiles:
            idx = max(0, min(int(profile_index or 0), len(profiles) - 1))
            chosen = profiles[idx]
            if isinstance(chosen, dict):
                pid = str(chosen.get("profileId") or chosen.get("id") or "")
                if pid:
                    self.session["profileId"] = pid
                    self.session["profileIndex"] = idx
                    self.session["profileName"] = str(chosen.get("displayName") or chosen.get("name") or "")
                    self.session["kidsMode"] = bool(chosen.get("kidsMode"))
            self.save_session()
            return bool(self.session.get("profileId"))

        return bool(self.session.get("profileId"))

    def refresh_token(self):
        if not self.has_session():
            return False
        try:
            resp = requests.post(
                API_BASE + "/v1/oauth2/userinfo",
                headers=self.build_headers(),
                json=self.device_payload(),
                timeout=15,
            )
            if resp.status_code == 200:
                body = resp.json()
                data = body.get("data", body) if isinstance(body, dict) else {}
                if isinstance(data, dict) and data.get("accessToken"):
                    self._apply_token_dict(data)
                    self.save_session()
                    return True
        except Exception:
            pass
        return False

    def ensure_valid_token(self, profile_index=0):
        if not self.has_session():
            return False
        if self.is_token_expired():
            if not self.refresh_token():
                return False
        if not self.session.get("profileId") or not self.session.get("profileName"):
            self.fetch_profile(profile_index)
        return True

    def start_device_link(self, profile_index=0, on_code=None, on_tick=None, is_canceled=None, timeout=180):
        ws = SimpleWSSClient()
        code = ""
        try:
            ws.connect(WS_URL, timeout=15)
            req = {
                "name": "key-request",
                "data": self.device_payload(),
            }
            ws.send_text(json.dumps(req))
            deadline = time.time() + timeout

            while True:
                if is_canceled and is_canceled():
                    return False, "canceled"
                remaining = deadline - time.time()
                if remaining <= 0:
                    return False, "timeout"

                try:
                    raw = ws.recv_text(timeout=min(1.0, remaining))
                except socket.timeout:
                    if code and on_tick:
                        on_tick(code, int(max(0, deadline - time.time())))
                    continue
                except EOFError:
                    return False, "closed"

                if raw is None:
                    return False, "closed"

                try:
                    evt = json.loads(raw)
                except Exception:
                    continue

                name = evt.get("name")
                data = evt.get("data") or {}
                if name == "key-request":
                    code = str(data.get("code") or "")
                    if code and on_code:
                        on_code(code)
                elif name == "key-validation":
                    if data.get("success") and isinstance(data.get("token"), dict):
                        self._apply_token_dict(data["token"])
                        self.fetch_profile(profile_index)
                        self.save_session()
                        return True, ""
                    return False, "validation_failed"
        except Exception as exc:
            return False, str(exc)
        finally:
            ws.close()
