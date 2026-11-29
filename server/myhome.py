#!/usr/bin/env python3
"""myHome 통합 홈 웹 리모컨 (Shield TV + Google Nest Hub + Windows PC)."""

from __future__ import annotations

import argparse
import base64
import hmac
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from kodi_client import DEFAULT_KODI_PASSWORD, DEFAULT_KODI_PORT, DEFAULT_KODI_USER, KodiClient
from nest_cast import DEFAULT_CAST_PORT, NestCastController, get_lan_ip
from pc_control import DEFAULT_PC_PORT, PCController, discover_pc_agents
from shield_atv_remote import ShieldATVRemote, discover_android_tvs

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
CONFIG_EXAMPLE_PATH = BASE_DIR / "config.example.json"
ATV_CERT_DIR = BASE_DIR / ".atv_certs"

DEFAULT_HOST = "192.168.1.10"
DEFAULT_PORT = 5555
MAX_JSON_BODY_BYTES = 30 * 1024 * 1024

_CONFIG_LOCK = threading.RLock()


def _resolve_config_path() -> Path:
    env_config = os.environ.get("CONFIG_PATH", "").strip()
    if env_config:
        return Path(env_config)
    env_data_dir = os.environ.get("DATA_DIR", "").strip()
    if env_data_dir:
        return Path(env_data_dir) / "config.json"
    data_config = BASE_DIR / "data" / "config.json"
    if data_config.exists():
        return data_config
    return BASE_DIR / "config.json"


_INITIAL_CONFIG_PATH = _resolve_config_path()
CONFIG_PATH = _INITIAL_CONFIG_PATH


def _get_config_path() -> Path:
    if CONFIG_PATH != _INITIAL_CONFIG_PATH:
        return Path(CONFIG_PATH)
    return _resolve_config_path()
_KEYCODE_RE = re.compile(r"^(?:KEYCODE_[A-Z0-9_]+|\d+)$")
_PACKAGE_RE = re.compile(r"^[a-zA-Z0-9_.]+$")

KEYCODES: dict[str, str] = {
    "up": "KEYCODE_DPAD_UP",
    "down": "KEYCODE_DPAD_DOWN",
    "left": "KEYCODE_DPAD_LEFT",
    "right": "KEYCODE_DPAD_RIGHT",
    "ok": "KEYCODE_DPAD_CENTER",
    "center": "KEYCODE_DPAD_CENTER",
    "select": "KEYCODE_DPAD_CENTER",
    "enter": "KEYCODE_ENTER",
    "back": "KEYCODE_BACK",
    "home": "KEYCODE_HOME",
    "menu": "KEYCODE_MENU",
    "power": "KEYCODE_POWER",
    "sleep": "KEYCODE_SLEEP",
    "wake": "KEYCODE_WAKEUP",
    "volup": "KEYCODE_VOLUME_UP",
    "voldown": "KEYCODE_VOLUME_DOWN",
    "mute": "KEYCODE_VOLUME_MUTE",
    "play": "KEYCODE_MEDIA_PLAY",
    "pause": "KEYCODE_MEDIA_PAUSE",
    "playpause": "KEYCODE_MEDIA_PLAY_PAUSE",
    "stop": "KEYCODE_MEDIA_STOP",
    "next": "KEYCODE_MEDIA_NEXT",
    "prev": "KEYCODE_MEDIA_PREVIOUS",
    "rewind": "KEYCODE_MEDIA_REWIND",
    "ff": "KEYCODE_MEDIA_FAST_FORWARD",
    "search": "KEYCODE_SEARCH",
    "del": "KEYCODE_DEL",
    "backspace": "KEYCODE_DEL",
}

APP_PRESETS: dict[str, dict[str, str]] = {
    "youtube": {"label": "YouTube", "package": "com.google.android.youtube.tv"},
    "netflix": {"label": "Netflix", "package": "com.netflix.ninja"},
    "plex": {"label": "Plex", "package": "com.plexapp.android"},
    "disney": {"label": "Disney+", "package": "com.disney.disneyplus"},
    "spotify": {"label": "Spotify", "package": "com.spotify.tv.android"},
    "kodi": {"label": "Kodi", "package": "org.xbmc.kodi"},
    "twitch": {"label": "Twitch", "package": "tv.twitch.android.app"},
    "tving": {"label": "TVING", "package": "net.cj.cjhv.gs.tving"},
    "wavve": {"label": "Wavve", "package": "kr.co.captv.pooqV2"},
    "coupang": {"label": "Coupang Play", "package": "com.coupang.mobile.play"},
    "prime": {"label": "Prime Video", "package": "com.amazon.amazonvideo.livingroom"},
    "settings": {"label": "설정", "package": "com.android.tv.settings"},
}


def _env_str(key: str, default: str = "") -> str:
    val = os.environ.get(key)
    if val is not None and val.strip() != "":
        return val.strip()
    return str(default) if default is not None else ""


def _env_int(key: str, default: int) -> int:
    val = os.environ.get(key)
    if val is not None and val.strip() != "":
        return int(val.strip())
    return int(default)


def _default_config() -> dict[str, Any]:
    if CONFIG_EXAMPLE_PATH.exists():
        try:
            data = json.loads(CONFIG_EXAMPLE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"host": DEFAULT_HOST, "port": DEFAULT_PORT}


def _write_config_atomic(cfg_path: Path, content: str) -> None:
    os.makedirs(cfg_path.parent, exist_ok=True)
    tmp_path = cfg_path.with_name(f"{cfg_path.name}.tmp")
    try:
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, cfg_path)
    except OSError:
        # Docker 단일 파일 볼륨 마운트에서는 os.replace가 EXDEV/EBUSY를 낼 수 있어 직접 쓰기로 폴백
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        cfg_path.write_text(content, encoding="utf-8")


def load_config() -> dict[str, Any]:
    cfg_path = _get_config_path()
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {"host": DEFAULT_HOST, "port": DEFAULT_PORT}

    with _CONFIG_LOCK:
        if cfg_path.exists():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
            return {"host": DEFAULT_HOST, "port": DEFAULT_PORT}

        default_cfg = _default_config()
        try:
            if CONFIG_EXAMPLE_PATH.exists():
                raw = CONFIG_EXAMPLE_PATH.read_text(encoding="utf-8")
            else:
                raw = json.dumps(default_cfg, indent=2, ensure_ascii=False)
            _write_config_atomic(cfg_path, raw)
        except OSError:
            pass
        return default_cfg


def save_config(cfg: dict[str, Any]) -> None:
    with _CONFIG_LOCK:
        cfg_path = _get_config_path()
        merged = load_config()
        merged.update(cfg)
        content = json.dumps(merged, indent=2, ensure_ascii=False)
        _write_config_atomic(cfg_path, content)


def find_adb() -> str:
    env_adb = os.environ.get("ADB_PATH")
    if env_adb and Path(env_adb).exists():
        return env_adb
    which_adb = shutil.which("adb")
    if which_adb:
        return which_adb
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    raise FileNotFoundError(
        "adb 실행 파일을 찾을 수 없습니다. PATH에 추가하거나 ADB_PATH 환경변수를 설정해 주세요."
    )


class ShieldADB:
    def __init__(self, host: str, port: int = DEFAULT_PORT):
        self.host = host
        self.port = port
        self._adb: str | None = None

    @property
    def serial(self) -> str:
        return f"{self.host}:{self.port}"

    def _adb_path(self) -> str:
        # adb는 처음 필요할 때 찾는다: adb 없이도 Kodi·Nest·PC 기능은 동작해야 한다.
        if self._adb is None:
            self._adb = find_adb()
        return self._adb

    def _run(self, args: list[str], timeout: float = 8.0, binary: bool = False) -> subprocess.CompletedProcess:
        cmd = [self._adb_path(), *args]
        return subprocess.run(
            cmd,
            capture_output=True,
            text=not binary,
            timeout=timeout,
            encoding=None if binary else "utf-8",
            errors=None if binary else "replace",
        )

    def _run_device(self, args: list[str], timeout: float = 8.0, binary: bool = False) -> subprocess.CompletedProcess:
        return self._run(["-s", self.serial, *args], timeout=timeout, binary=binary)

    def connect(self) -> dict[str, Any]:
        res = self._run(["connect", self.serial], timeout=6.0)
        output = (res.stdout + "\n" + res.stderr).strip()
        state = self.device_state()
        ok = state == "device"
        return {
            "ok": ok,
            "state": state,
            "serial": self.serial,
            "output": output,
        }

    def disconnect(self) -> dict[str, Any]:
        res = self._run(["disconnect", self.serial], timeout=5.0)
        output = (res.stdout + "\n" + res.stderr).strip()
        return {"ok": res.returncode == 0, "output": output}

    def device_state(self) -> str:
        try:
            res = self._run(["devices"], timeout=5.0)
        except FileNotFoundError:
            return "adb_unavailable"
        for line in res.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0] == self.serial:
                return parts[1]
        return "disconnected"

    def status(self) -> dict[str, Any]:
        state = self.device_state()
        info: dict[str, Any] = {
            "host": self.host,
            "port": self.port,
            "serial": self.serial,
            "state": state,
            "connected": state == "device",
            "model": None,
            "wakefulness": None,
            "foreground_app": None,
        }
        if state != "device":
            return info

        model_res = self._run_device(["shell", "getprop", "ro.product.model"], timeout=4.0)
        if model_res.returncode == 0:
            info["model"] = model_res.stdout.strip() or None

        power_res = self._run_device(["shell", "dumpsys power | grep -m 1 mWakefulness="], timeout=4.0)
        if power_res.returncode == 0 and "=" in power_res.stdout:
            info["wakefulness"] = power_res.stdout.strip().split("=", 1)[-1].strip()

        win_res = self._run_device(["shell", "dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'"], timeout=4.0)
        if win_res.returncode == 0:
            m = re.search(r"([a-zA-Z0-9_.]+)/[a-zA-Z0-9_.$]+", win_res.stdout)
            if m:
                info["foreground_app"] = m.group(1)

        return info

    def ensure_connected(self) -> None:
        if self.device_state() != "device":
            result = self.connect()
            if not result["ok"]:
                raise RuntimeError(
                    f"Shield({self.serial})에 연결되지 않았습니다 (상태: {result['state']}). "
                    f"출력: {result['output']}"
                )

    def send_key(self, key: str) -> dict[str, Any]:
        key_clean = key.strip()
        key_lower = key_clean.lower()
        key_upper = key_clean.upper()
        if key_lower in KEYCODES:
            keycode = KEYCODES[key_lower]
        elif _KEYCODE_RE.fullmatch(key_upper):
            keycode = key_upper
        else:
            raise ValueError(f"알 수 없는 키 이름입니다: {key}")

        self.ensure_connected()
        res = self._run_device(["shell", "input", "keyevent", keycode], timeout=5.0)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip() or f"keyevent 실패: {keycode}")
        return {"ok": True, "key": key_lower, "keycode": keycode}

    def send_text(self, text: str) -> dict[str, Any]:
        if not text:
            raise ValueError("전송할 텍스트가 비어 있습니다.")
        self.ensure_connected()
        escaped = text.replace("\\", "\\\\").replace(" ", "%s")
        escaped = re.sub(r'(["\'`$&|;<>()!*?#~])', r"\\\1", escaped)
        res = self._run_device(["shell", "input", "text", escaped], timeout=6.0)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip() or "텍스트 입력 실패")
        return {"ok": True, "text": text}

    def launch_app(self, app_or_pkg: str) -> dict[str, Any]:
        key = app_or_pkg.strip().lower()
        pkg = APP_PRESETS[key]["package"] if key in APP_PRESETS else app_or_pkg.strip()
        if not _PACKAGE_RE.fullmatch(pkg):
            raise ValueError(f"올바르지 않은 앱 패키지명입니다: {pkg}")
        self.ensure_connected()

        for category in ("android.intent.category.LEANBACK_LAUNCHER", "android.intent.category.LAUNCHER"):
            res = self._run_device(
                ["shell", "monkey", "-p", pkg, "-c", category, "1"],
                timeout=8.0,
            )
            out = (res.stdout + "\n" + res.stderr).strip()
            if res.returncode == 0 and "No activities found" not in out:
                return {"ok": True, "package": pkg, "category": category}

        raise RuntimeError(f"앱을 실행할 수 없습니다: {pkg} (설치되어 있는지 확인해 주세요)")

    def list_apps(self, third_party_only: bool = True) -> list[str]:
        self.ensure_connected()
        args = ["shell", "pm", "list", "packages"]
        if third_party_only:
            args.append("-3")
        res = self._run_device(args, timeout=10.0)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip() or "앱 목록 조회 실패")
        pkgs = [
            line.replace("package:", "").strip()
            for line in res.stdout.splitlines()
            if line.startswith("package:")
        ]
        return sorted(pkgs)

    def screenshot(self) -> bytes:
        self.ensure_connected()
        res = self._run_device(["exec-out", "screencap", "-p"], timeout=12.0, binary=True)
        if res.returncode != 0 or not res.stdout.startswith(b"\x89PNG"):
            raise RuntimeError("스크린샷 캡처에 실패했습니다 (DRM 보호 화면이거나 연결 오류일 수 있습니다).")
        return res.stdout

    def shell(self, command: str) -> dict[str, Any]:
        self.ensure_connected()
        res = self._run_device(["shell", command], timeout=15.0)
        return {
            "ok": res.returncode == 0,
            "returncode": res.returncode,
            "stdout": res.stdout,
            "stderr": res.stderr,
        }


def _get_header(headers: Any, name: str) -> str:
    if hasattr(headers, "get"):
        val = headers.get(name)
        if val is not None:
            return str(val)
    target = name.lower()
    if hasattr(headers, "items"):
        for k, v in headers.items():
            if str(k).lower() == target and v is not None:
                return str(v)
    return ""


def _is_public_nest_callback(path: str, method: str) -> bool:
    if method != "GET":
        return False
    return (
        (path.startswith("/api/nest/tts/") and path.endswith(".mp3"))
        or path.startswith("/api/nest/board/")
        or path.startswith("/api/nest/media/")
    )


def is_request_authorized(headers: Any, expected_token: str) -> bool:
    token = (expected_token or "").strip()
    if not token:
        return True

    x_token = _get_header(headers, "X-MyHome-Token").strip()
    if x_token and hmac.compare_digest(x_token, token):
        return True

    auth_header = _get_header(headers, "Authorization").strip()
    parts = auth_header.split(None, 1)
    if len(parts) == 2:
        scheme = parts[0].lower()
        cred = parts[1].strip()
        if scheme == "bearer":
            return bool(cred) and hmac.compare_digest(cred, token)
        if scheme == "basic":
            try:
                decoded = base64.b64decode(cred.encode("ascii"), validate=True).decode("utf-8")
            except Exception:
                return False
            user, sep, password = decoded.partition(":")
            if not sep:
                return False
            if password and hmac.compare_digest(password, token):
                return True
            if password == "" and user and hmac.compare_digest(user, token):
                return True

    return False


def make_handler(
    controller: ShieldADB,
    nest: NestCastController,
    atv: ShieldATVRemote,
    pc: PCController,
    kodi: KodiClient,
    web_bind: str = "0.0.0.0",
    web_port: int = 8765,
    auth_token: str = "",
):
    auth_token_clean = (auth_token or "").strip()

    class RemoteHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write(f"[web] {self.address_string()} - {fmt % args}\n")

        def _send_json(
            self,
            data: Any,
            status: int = HTTPStatus.OK,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if extra_headers:
                for key, value in extra_headers.items():
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _require_auth_if_api(self, path: str, method: str) -> bool:
            if not auth_token_clean:
                return True
            if not (path == "/api" or path.startswith("/api/")):
                return True
            if _is_public_nest_callback(path, method):
                return True
            if is_request_authorized(self.headers, auth_token_clean):
                return True
            self._send_json(
                {"ok": False, "error": "unauthorized"},
                HTTPStatus.UNAUTHORIZED,
                extra_headers={"WWW-Authenticate": 'Bearer realm="myHome"'},
            )
            return False

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > MAX_JSON_BODY_BYTES:
                raise ValueError(f"요청 본문이 너무 큽니다 (최대 {MAX_JSON_BODY_BYTES // (1024 * 1024)}MB).")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if not self._require_auth_if_api(path, "GET"):
                return

            if path in ("/", "/index.html"):
                html_path = WEB_DIR / "index.html"
                if not html_path.exists():
                    self.send_error(HTTPStatus.NOT_FOUND, "web/index.html not found")
                    return
                content = html_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return

            if path == "/api/status":
                try:
                    data = controller.status()
                    data["presets"] = APP_PRESETS
                    data["remote_v2"] = atv.status()
                    data["key_transport"] = "remote_v2" if atv.is_connected else ("adb" if data["connected"] else "none")
                    data["auth_enabled"] = bool(auth_token_clean)
                    self._send_json(data)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/apps":
                try:
                    pkgs = controller.list_apps(third_party_only=True)
                    self._send_json({"ok": True, "packages": pkgs})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/screenshot":
                try:
                    png = controller.screenshot()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(png)))
                    self.end_headers()
                    self.wfile.write(png)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/shield/discover":
                try:
                    devices = discover_android_tvs(timeout=3.5)
                    self._send_json({"ok": True, "devices": devices})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/nest/discover":
                try:
                    devices = nest.discover(timeout=4.0)
                    self._send_json({"ok": True, "devices": devices})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/pc/discover":
                try:
                    devices = discover_pc_agents(port=pc.port, host_hint=pc.host)
                    self._send_json({"ok": True, "devices": devices})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/nest/status":
                try:
                    self._send_json(nest.status())
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/pc/status":
                try:
                    self._send_json(pc.status())
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/kodi/status":
                try:
                    self._send_json(kodi.status())
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/kodi/channels":
                try:
                    qs = parse_qs(parsed.query)
                    limit_raw = (qs.get("limit") or ["100"])[0]
                    limit = int(limit_raw) if str(limit_raw).isdigit() else 100
                    channels = kodi.get_channels(limit=limit)
                    resp_data: dict[str, Any] = {"ok": True, "channels": channels}
                    if not channels:
                        resp_data["message"] = "PVR TV 채널이 없거나 PVR 클라이언트가 활성화되지 않았습니다."
                    self._send_json(resp_data)
                except Exception as exc:
                    self._send_json({"ok": True, "channels": [], "message": str(exc)})
                return

            if path == "/api/kodi/thumb":
                try:
                    qs = parse_qs(parsed.query)
                    img_path = (qs.get("path") or [""])[0]
                    img_bytes, content_type = kodi.fetch_thumbnail(img_path)
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Cache-Control", "max-age=300")
                    self.send_header("Content-Length", str(len(img_bytes)))
                    self.end_headers()
                    self.wfile.write(img_bytes)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path.startswith("/api/nest/tts/") and path.endswith(".mp3"):
                token = path[len("/api/nest/tts/") : -len(".mp3")]
                audio = nest.get_tts_audio(token)
                if audio is None:
                    self.send_error(HTTPStatus.NOT_FOUND, "TTS audio not found")
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(audio)))
                self.end_headers()
                self.wfile.write(audio)
                return

            if path.startswith("/api/nest/board/"):
                token = path[len("/api/nest/board/") :].strip("/")
                page = nest.get_board_html(token)
                if page is None:
                    self.send_error(HTTPStatus.NOT_FOUND, "Board not found")
                    return
                encoded = page.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
                return

            if path.startswith("/api/nest/media/"):
                token = path[len("/api/nest/media/") :].strip("/")
                item = nest.get_stored_media(token)
                if item is None:
                    self.send_error(HTTPStatus.NOT_FOUND, "Media not found")
                    return
                raw_bytes, mime = item
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw_bytes)))
                self.end_headers()
                self.wfile.write(raw_bytes)
                return

            if not path.startswith("/api/") and path != "/api":
                self._serve_static_file(path)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def _serve_static_file(self, raw_path: str) -> None:
            decoded = unquote(raw_path)
            if (
                "\x00" in decoded
                or "\\" in raw_path
                or "\\" in decoded
                or any(part == ".." for part in decoded.split("/"))
            ):
                self.send_error(HTTPStatus.FORBIDDEN)
                return

            rel_path = decoded.lstrip("/")
            if not rel_path:
                self.send_error(HTTPStatus.NOT_FOUND)
                return

            web_root = WEB_DIR.resolve()
            try:
                candidate = (web_root / rel_path).resolve()
            except (OSError, ValueError):
                self.send_error(HTTPStatus.FORBIDDEN)
                return

            if not candidate.is_relative_to(web_root):
                self.send_error(HTTPStatus.FORBIDDEN)
                return

            if not candidate.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return

            content_type = {
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".mjs": "application/javascript; charset=utf-8",
                ".html": "text/html; charset=utf-8",
                ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
                ".ico": "image/x-icon",
                ".woff": "font/woff",
                ".woff2": "font/woff2",
            }.get(candidate.suffix.lower())
            if not content_type:
                guessed, _ = mimetypes.guess_type(str(candidate))
                content_type = guessed or "application/octet-stream"

            content = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if not self._require_auth_if_api(path, "POST"):
                return
            try:
                body = self._read_json()

                if path == "/api/connect":
                    new_host = body.get("host")
                    new_port = body.get("port")
                    if new_host:
                        controller.host = str(new_host).strip()
                        atv.set_host(controller.host)
                        kodi.set_fallback_host(controller.host)
                    if new_port:
                        controller.port = int(new_port)
                    save_config({"host": controller.host, "port": controller.port})
                    result = controller.connect()
                    atv.try_auto_connect()
                    self._send_json(result, HTTPStatus.OK if result["ok"] else HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/key":
                    key = str(body.get("key", "")).strip()
                    force_adb = bool(body.get("force_adb", False))
                    key_lower = key.lower()
                    key_upper = key.upper()
                    keycode = (
                        KEYCODES[key_lower]
                        if key_lower in KEYCODES
                        else (key_upper if _KEYCODE_RE.fullmatch(key_upper) else None)
                    )
                    if not force_adb and keycode and atv.send_key(keycode):
                        self._send_json({"ok": True, "key": key_lower, "keycode": keycode, "transport": "remote_v2"})
                        return
                    res = controller.send_key(key)
                    res["transport"] = "adb"
                    self._send_json(res)
                    return

                if path == "/api/atv/pair/start":
                    host = str(body.get("host", "") or "").strip() or controller.host
                    if host != controller.host:
                        controller.host = host
                        kodi.set_fallback_host(controller.host)
                        save_config({"host": controller.host, "port": controller.port})
                    self._send_json(atv.start_pairing(host=host))
                    return

                if path == "/api/atv/pair/finish":
                    code = str(body.get("code", "")).strip()
                    self._send_json(atv.finish_pairing(code))
                    return

                if path == "/api/atv/connect":
                    host = str(body.get("host", "") or "").strip() or controller.host
                    self._send_json({"ok": True, **atv.connect(host=host)})
                    return

                if path == "/api/text":
                    text = str(body.get("text", ""))
                    self._send_json(controller.send_text(text))
                    return

                if path == "/api/app":
                    app_name = str(body.get("app", ""))
                    self._send_json(controller.launch_app(app_name))
                    return

                if path == "/api/nest/connect":
                    host = str(body.get("host", "")).strip()
                    port = int(body.get("port") or DEFAULT_CAST_PORT)
                    name = str(body.get("name", "")).strip()
                    status = nest.connect(host=host, port=port, name=name)
                    save_config(
                        {
                            "nest_host": nest.host,
                            "nest_port": nest.port,
                            "nest_name": nest.name,
                        }
                    )
                    self._send_json({"ok": True, **status})
                    return

                if path == "/api/nest/volume":
                    if "level" in body and body["level"] is not None:
                        status = nest.set_volume(int(body["level"]))
                    else:
                        status = nest.adjust_volume(str(body.get("action", "")))
                    self._send_json({"ok": True, **status})
                    return

                if path == "/api/nest/media":
                    action = str(body.get("action", ""))
                    status = nest.media_action(action)
                    self._send_json({"ok": True, **status})
                    return

                if path == "/api/nest/tts":
                    if web_bind in ("127.0.0.1", "localhost"):
                        raise RuntimeError(
                            "TTS 재생을 위해서는 웹 서버를 `--bind 0.0.0.0`으로 실행해야 Nest 기기가 오디오를 받아갈 수 있습니다."
                        )
                    text = str(body.get("text", ""))
                    lang = str(body.get("lang", "ko") or "ko")
                    lan_ip = get_lan_ip(nest.host or None)
                    base_url = f"http://{lan_ip}:{web_port}"
                    res = nest.speak_tts(text=text, base_url=base_url, lang=lang)
                    self._send_json(res)
                    return

                if path == "/api/nest/play":
                    url = str(body.get("url", ""))
                    title = str(body.get("title", "로컬 미디어") or "로컬 미디어")
                    content_type = str(body.get("content_type", "") or "")
                    res = nest.play_url(url=url, content_type=content_type, title=title)
                    self._send_json(res)
                    return

                if path == "/api/nest/web":
                    url = str(body.get("url", ""))
                    force = bool(body.get("force", True))
                    reload_seconds = int(body.get("reload_seconds", 0) or 0)
                    res = nest.cast_webpage(url=url, force=force, reload_seconds=reload_seconds)
                    self._send_json(res)
                    return

                if path == "/api/nest/board":
                    if web_bind in ("127.0.0.1", "localhost"):
                        raise RuntimeError(
                            "알림판 표시를 위해서는 웹 서버를 `--bind 0.0.0.0`으로 실행해야 Nest가 화면을 불러올 수 있습니다."
                        )
                    title = str(body.get("title", "알림") or "알림")
                    message = str(body.get("message", ""))
                    theme = str(body.get("theme", "dark") or "dark")
                    lan_ip = get_lan_ip(nest.host or None)
                    base_url = f"http://{lan_ip}:{web_port}"
                    res = nest.show_board(title=title, message=message, base_url=base_url, theme=theme)
                    self._send_json(res)
                    return

                if path == "/api/nest/upload":
                    if web_bind in ("127.0.0.1", "localhost"):
                        raise RuntimeError(
                            "로컬 파일 전송을 위해서는 웹 서버를 `--bind 0.0.0.0`으로 실행해야 합니다."
                        )
                    filename = str(body.get("filename", "upload") or "upload")
                    content_type = str(body.get("content_type", "") or "")
                    b64 = str(body.get("data_base64", ""))
                    if "," in b64 and b64.startswith("data:"):
                        header, b64 = b64.split(",", 1)
                        if not content_type and ";" in header:
                            content_type = header[5:].split(";", 1)[0]
                    raw_bytes = base64.b64decode(b64)
                    if len(raw_bytes) > 20 * 1024 * 1024:
                        raise ValueError("파일 크기는 최대 20MB까지 지원합니다.")
                    lan_ip = get_lan_ip(nest.host or None)
                    base_url = f"http://{lan_ip}:{web_port}"
                    res = nest.cast_uploaded_media(
                        data=raw_bytes, filename=filename, base_url=base_url, content_type=content_type
                    )
                    self._send_json(res)
                    return

                if path == "/api/nest/youtube":
                    url = str(body.get("url", ""))
                    res = nest.play_youtube(url)
                    self._send_json(res)
                    return

                if path == "/api/pc/config":
                    new_host = body.get("host")
                    new_port = body.get("port")
                    new_mac = body.get("mac")
                    new_token = body.get("token")
                    pc.configure(
                        host=str(new_host) if new_host is not None else None,
                        port=int(new_port) if new_port else None,
                        mac=str(new_mac) if new_mac is not None else None,
                        token=str(new_token) if new_token is not None else None,
                    )
                    cfg_patch: dict[str, Any] = {
                        "pc_host": pc.host,
                        "pc_port": pc.port,
                        "pc_mac": pc.mac,
                    }
                    if new_token is not None and str(new_token).strip():
                        cfg_patch["pc_token"] = pc.token
                    save_config(cfg_patch)
                    self._send_json(pc.status())
                    return

                if path == "/api/pc/wol":
                    self._send_json(pc.wol())
                    return

                if path == "/api/pc/power":
                    action = str(body.get("action", ""))
                    self._send_json(pc.power(action))
                    return

                if path == "/api/pc/volume":
                    if "level" in body and body["level"] is not None:
                        res = pc.volume(level=int(body["level"]))
                    else:
                        res = pc.volume(action=str(body.get("action", "")))
                    self._send_json(res)
                    return

                if path == "/api/pc/media":
                    action = str(body.get("action", ""))
                    self._send_json(pc.media(action))
                    return

                if path == "/api/pc/url":
                    url = str(body.get("url", ""))
                    self._send_json(pc.open_url(url))
                    return

                if path == "/api/pc/app":
                    preset = str(body.get("preset", ""))
                    self._send_json(pc.launch_app(preset))
                    return

                if path == "/api/pc/clipboard":
                    text = str(body.get("text", ""))
                    self._send_json(pc.send_clipboard(text))
                    return

                if path == "/api/pc/mouse":
                    action = str(body.get("action", ""))
                    dx = int(round(float(body.get("dx", 0) or 0)))
                    dy = int(round(float(body.get("dy", 0) or 0)))
                    button = str(body.get("button", "left") or "left")
                    delta = int(round(float(body.get("delta", 0) or 0)))
                    self._send_json(pc.mouse(action=action, dx=dx, dy=dy, button=button, delta=delta))
                    return

                if path == "/api/pc/key":
                    key = str(body.get("key", ""))
                    raw_mods = body.get("modifiers")
                    modifiers = [str(m) for m in raw_mods] if isinstance(raw_mods, list) else []
                    self._send_json(pc.key(key=key, modifiers=modifiers))
                    return

                if path == "/api/pc/text":
                    text = str(body.get("text", ""))
                    enter = bool(body.get("enter", False))
                    self._send_json(pc.type_text(text=text, enter=enter))
                    return

                if path == "/api/kodi/config":
                    new_host = body.get("host")
                    new_port = body.get("port")
                    new_user = body.get("user")
                    new_password = body.get("password")
                    clear_password = bool(body.get("clear_password", False))

                    pw_to_set: str | None = None
                    if clear_password:
                        pw_to_set = ""
                    elif new_password is not None and str(new_password) != "":
                        pw_to_set = str(new_password)

                    kodi.update_config(
                        host=str(new_host) if new_host is not None else None,
                        port=int(new_port) if new_port is not None and str(new_port).strip() != "" else None,
                        user=str(new_user) if new_user is not None else None,
                        password=pw_to_set,
                    )
                    cfg_patch: dict[str, Any] = {
                        "kodi_host": kodi.host,
                        "kodi_port": kodi.port,
                        "kodi_user": kodi.user,
                    }
                    if pw_to_set is not None:
                        cfg_patch["kodi_password"] = kodi.password
                    save_config(cfg_patch)
                    self._send_json(kodi.status())
                    return

                if path == "/api/kodi/player":
                    action = str(body.get("action", ""))
                    seek_value: Any = None
                    if action.strip().lower() == "seek":
                        if "step" in body and body["step"]:
                            seek_value = {"step": str(body["step"])}
                        elif "seconds" in body and body["seconds"] is not None:
                            seek_value = {"seconds": float(body["seconds"])}
                        elif "percentage" in body and body["percentage"] is not None:
                            seek_value = {"percentage": float(body["percentage"])}
                        elif "value" in body:
                            seek_value = body["value"]
                    self._send_json(kodi.player_control(action=action, value=seek_value))
                    return

                if path == "/api/kodi/volume":
                    level = int(body["level"]) if "level" in body and body["level"] is not None else None
                    action = str(body.get("action", "")) if body.get("action") is not None else None
                    self._send_json(kodi.set_volume(level=level, action=action))
                    return

                if path == "/api/kodi/text":
                    text = str(body.get("text", ""))
                    done = bool(body.get("done", True))
                    self._send_json(kodi.send_text(text=text, done=done))
                    return

                if path == "/api/kodi/subtitle":
                    enable = bool(body["enable"]) if "enable" in body and body["enable"] is not None else None
                    index = int(body["index"]) if "index" in body and body["index"] is not None else None
                    action = str(body.get("action", "")) if body.get("action") is not None else None
                    self._send_json(kodi.set_subtitle(enable=enable, index=index, action=action))
                    return

                if path == "/api/kodi/audio":
                    index = int(body["index"]) if "index" in body and body["index"] is not None else None
                    action = str(body.get("action", "")) if body.get("action") is not None else None
                    self._send_json(kodi.set_audio_stream(index=index, action=action))
                    return

                if path == "/api/kodi/notify":
                    title = str(body.get("title", "myHome") or "myHome")
                    message = str(body.get("message", ""))
                    displaytime = int(body.get("displaytime", 5000) or 5000)
                    image = str(body.get("image", "info") or "info")
                    self._send_json(
                        kodi.notify(title=title, message=message, displaytime=displaytime, image=image)
                    )
                    return

                if path == "/api/kodi/open":
                    url = str(body.get("url", "") or "")
                    addon_id = str(body.get("addon_id", "") or "")
                    channel_id = (
                        int(body["channel_id"])
                        if "channel_id" in body and body["channel_id"] is not None and str(body["channel_id"]).strip() != ""
                        else None
                    )
                    window_path = str(body.get("window_path", "") or "")
                    self._send_json(
                        kodi.open_item(
                            url=url,
                            addon_id=addon_id,
                            channel_id=channel_id,
                            window_path=window_path,
                        )
                    )
                    return

                self.send_error(HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

    return RemoteHandler


def build_parser(default_host: str, default_port: int) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="myhome",
        description="myHome 통합 홈 웹 리모컨 & Shield ADB CLI",
    )
    parser.add_argument("--host", default=default_host, help=f"Shield IP 주소 (기본값: {default_host})")
    parser.add_argument("--port", type=int, default=default_port, help=f"ADB 포트 (기본값: {default_port})")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("connect", help="Shield ADB 연결")
    sub.add_parser("disconnect", help="Shield ADB 연결 해제")
    sub.add_parser("status", help="연결 상태, 모델명, 전원 상태, 실행 중 앱 조회")

    p_key = sub.add_parser("key", help="리모컨 키 입력 전송")
    p_key.add_argument("keys", nargs="+", help=f"전송할 키 목록 ({', '.join(sorted(KEYCODES))})")

    p_text = sub.add_parser("text", help="텍스트 입력 전송")
    p_text.add_argument("value", help="입력할 문자열")

    p_app = sub.add_parser("app", help="앱 실행 (프리셋 이름 또는 패키지명)")
    p_app.add_argument("name", help=f"프리셋({', '.join(APP_PRESETS)}) 또는 패키지명")

    p_apps = sub.add_parser("apps", help="설치된 앱 패키지 목록 조회")
    p_apps.add_argument("--all", action="store_true", help="시스템 앱 포함 전체 조회")

    p_shot = sub.add_parser("screenshot", help="현재 화면 스크린샷 저장")
    p_shot.add_argument("output", nargs="?", default="shield_screen.png", help="저장할 PNG 파일 경로")

    p_shell = sub.add_parser("shell", help="ADB shell 명령 직접 실행")
    p_shell.add_argument("cmd", nargs=argparse.REMAINDER, help="실행할 셸 명령")

    p_web = sub.add_parser("web", help="로컬 웹 리모컨 서버 실행")
    p_web.add_argument("--bind", default="0.0.0.0", help="바인드 주소 (기본값: 0.0.0.0, TTS·LAN 공유 지원)")
    p_web.add_argument("--web-port", type=int, default=8765, help="웹 서버 포트 (기본값: 8765)")

    return parser


def main() -> int:
    cfg = load_config()
    default_host = _env_str("SHIELD_HOST", cfg.get("host", DEFAULT_HOST))
    default_port = _env_int("SHIELD_PORT", cfg.get("port", DEFAULT_PORT))

    parser = build_parser(default_host, default_port)
    args = parser.parse_args()

    controller = ShieldADB(args.host, args.port)

    try:
        if args.command == "connect":
            save_config({"host": args.host, "port": args.port})
            res = controller.connect()
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res["ok"] else 1

        if args.command == "disconnect":
            res = controller.disconnect()
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res["ok"] else 1

        if args.command == "status":
            print(json.dumps(controller.status(), indent=2, ensure_ascii=False))
            return 0

        if args.command == "key":
            for k in args.keys:
                res = controller.send_key(k)
                print(f"OK: {res['key']} ({res['keycode']})")
            return 0

        if args.command == "text":
            controller.send_text(args.value)
            print(f"OK: text sent ({args.value})")
            return 0

        if args.command == "app":
            res = controller.launch_app(args.name)
            print(f"OK: launched {res['package']}")
            return 0

        if args.command == "apps":
            for pkg in controller.list_apps(third_party_only=not args.all):
                print(pkg)
            return 0

        if args.command == "screenshot":
            png = controller.screenshot()
            out_path = Path(args.output)
            out_path.write_bytes(png)
            print(f"Saved: {out_path.resolve()} ({len(png):,} bytes)")
            return 0

        if args.command == "shell":
            cmd_str = " ".join(args.cmd).strip()
            if not cmd_str:
                print("실행할 shell 명령을 입력하세요.", file=sys.stderr)
                return 2
            res = controller.shell(cmd_str)
            if res["stdout"]:
                print(res["stdout"], end="")
            if res["stderr"]:
                print(res["stderr"], end="", file=sys.stderr)
            return res["returncode"]

        if args.command == "web":
            nest_host = _env_str("NEST_HOST", cfg.get("nest_host", ""))
            nest_port = _env_int("NEST_PORT", cfg.get("nest_port", DEFAULT_CAST_PORT))
            nest_name = _env_str("NEST_NAME", cfg.get("nest_name", ""))
            nest = NestCastController(host=nest_host, port=nest_port, name=nest_name)
            atv = ShieldATVRemote(host=controller.host, cert_dir=ATV_CERT_DIR)
            atv.try_auto_connect()
            pc_host = _env_str("PC_HOST", cfg.get("pc_host", ""))
            pc_port = _env_int("PC_PORT", cfg.get("pc_port", DEFAULT_PC_PORT))
            pc_mac = _env_str("PC_MAC", cfg.get("pc_mac", ""))
            pc_token = _env_str("PC_TOKEN", cfg.get("pc_token", ""))
            pc = PCController(host=pc_host, port=pc_port, mac=pc_mac, token=pc_token)
            kodi_host = _env_str("KODI_HOST", cfg.get("kodi_host", ""))
            kodi_port = _env_int("KODI_PORT", cfg.get("kodi_port", DEFAULT_KODI_PORT))
            kodi_user = _env_str("KODI_USER", cfg.get("kodi_user", DEFAULT_KODI_USER))
            kodi_password = _env_str("KODI_PASSWORD", cfg.get("kodi_password", DEFAULT_KODI_PASSWORD))
            kodi = KodiClient(
                host=kodi_host,
                port=kodi_port,
                user=kodi_user,
                password=kodi_password,
                fallback_host=controller.host,
            )
            myhome_token = _env_str("MYHOME_TOKEN", cfg.get("myhome_token", "") or "").strip()
            server = ThreadingHTTPServer(
                (args.bind, args.web_port),
                make_handler(
                    controller,
                    nest,
                    atv,
                    pc,
                    kodi,
                    web_bind=args.bind,
                    web_port=args.web_port,
                    auth_token=myhome_token,
                ),
            )
            lan_ip = get_lan_ip(nest_host or controller.host)
            auth_label = " | Auth: ON" if myhome_token else ""
            print(f"홈 웹 리모컨 실행 중: http://127.0.0.1:{args.web_port} (LAN: http://{lan_ip}:{args.web_port}){auth_label}")
            print(
                f"Shield: {controller.serial} | Kodi: {kodi.effective_host or '미설정'}:{kodi.port} "
                f"| Nest: {nest_host or '미설정'}:{nest_port} | PC: {pc_host or '미설정'}:{pc_port} (종료: Ctrl+C)"
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\n서버를 종료합니다.")
            finally:
                atv.close()
                nest.disconnect()
                server.server_close()
            return 0
    except Exception as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
