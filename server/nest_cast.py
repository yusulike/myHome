#!/usr/bin/env python3
"""Google Cast (Nest Mini / Nest Hub 등) 로컬 제어 모듈."""

from __future__ import annotations

import html
import io
import mimetypes
import re
import socket
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any
from urllib.parse import parse_qs, urlparse

try:
    import pychromecast
    from pychromecast.controllers.dashcast import DashCastController
    from pychromecast.controllers.youtube import YouTubeController
except ImportError:
    pychromecast = None  # type: ignore[assignment]
    DashCastController = None  # type: ignore[assignment]
    YouTubeController = None  # type: ignore[assignment]

try:
    from gtts import gTTS
except ImportError:
    gTTS = None  # type: ignore[assignment]

DEFAULT_CAST_PORT = 8009
MAX_TTS_CACHE = 20
MAX_BOARD_CACHE = 20
MAX_MEDIA_CACHE = 10

EXT_MIME_MAP: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".m3u8": "application/x-mpegURL",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
}


def get_lan_ip(target_host: str | None = None) -> str:
    """대상 기기가 접근 가능한 이 PC의 LAN IP를 추정합니다."""
    probe = target_host or "192.168.0.1"
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((probe, 80))
        return sock.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        sock.close()


def guess_content_type(url_or_name: str, fallback: str = "audio/mpeg") -> str:
    path = urlparse(url_or_name).path.lower()
    for ext, mime in EXT_MIME_MAP.items():
        if path.endswith(ext):
            return mime
    guessed, _ = mimetypes.guess_type(path)
    return guessed or fallback


def extract_youtube_id(url_or_id: str) -> str:
    raw = url_or_id.strip()
    if not raw:
        raise ValueError("YouTube URL 또는 영상 ID를 입력해 주세요.")
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", raw):
        return raw
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").lower()
    if "youtu.be" in host:
        vid = parsed.path.strip("/").split("/")[0]
        if vid:
            return vid
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            return parts[1]
    raise ValueError(f"유효한 YouTube URL 또는 영상 ID가 아닙니다: {url_or_id}")


def render_board_html(title: str, message: str, theme: str = "dark") -> str:
    themes = {
        "dark": ("#0b1220", "#e6edf3", "#60a5fa", "#162033"),
        "warm": ("#1f1608", "#fef3c7", "#f59e0b", "#2e210b"),
        "alert": ("#240b0e", "#fee2e2", "#f87171", "#3b1217"),
    }
    bg, fg, accent, card = themes.get(theme, themes["dark"])
    safe_title = html.escape(title.strip() or "알림")
    safe_msg = html.escape(message.strip()).replace("\n", "<br>")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: radial-gradient(circle at top right, {card}, {bg} 70%);
      color: {fg};
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans KR", sans-serif;
      width: 100vw;
      height: 100vh;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      padding: 44px 56px;
      overflow: hidden;
    }}
    .top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 2px solid rgba(255,255,255,0.12);
      padding-bottom: 18px;
    }}
    .badge {{
      font-size: 30px;
      font-weight: 800;
      color: {accent};
      letter-spacing: 0.5px;
    }}
    .clock {{
      font-size: 32px;
      font-weight: 700;
      opacity: 0.85;
      font-variant-numeric: tabular-nums;
    }}
    .main {{
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
      text-align: center;
      font-size: clamp(40px, 6.2vw, 76px);
      font-weight: 800;
      line-height: 1.35;
      word-break: keep-all;
      padding: 20px 10px;
    }}
    .footer {{
      text-align: right;
      font-size: 18px;
      opacity: 0.5;
    }}
  </style>
</head>
<body>
  <div class="top">
    <div class="badge">{safe_title}</div>
    <div id="clock" class="clock"></div>
  </div>
  <div class="main">{safe_msg}</div>
  <div class="footer">myHome Nest Display</div>
  <script>
    function tick() {{
      const d = new Date();
      const hh = String(d.getHours()).padStart(2, '0');
      const mm = String(d.getMinutes()).padStart(2, '0');
      document.getElementById('clock').textContent = hh + ':' + mm;
    }}
    tick();
    setInterval(tick, 10000);
  </script>
</body>
</html>"""


class NestCastController:
    """단일 Google Cast 기기 연결·볼륨·미디어·TTS·액정 디스플레이 제어를 담당합니다."""

    def __init__(self, host: str = "", port: int = DEFAULT_CAST_PORT, name: str = ""):
        self.host = host.strip()
        self.port = int(port or DEFAULT_CAST_PORT)
        self.name = name.strip()
        self._lock = threading.RLock()
        self._cast: Any = None
        self._dashcast: Any = None
        self._youtube: Any = None
        self._tts_cache: OrderedDict[str, bytes] = OrderedDict()
        self._board_cache: OrderedDict[str, str] = OrderedDict()
        self._media_cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()

    @staticmethod
    def is_available() -> bool:
        return pychromecast is not None

    def _require_pychromecast(self) -> None:
        if pychromecast is None:
            raise RuntimeError(
                "pychromecast 패키지가 설치되어 있지 않습니다. "
                "`pip install pychromecast gTTS`로 설치해 주세요."
            )

    def discover(self, timeout: float = 4.0) -> list[dict[str, Any]]:
        self._require_pychromecast()
        services, browser = pychromecast.discovery.discover_chromecasts(timeout=timeout)
        try:
            devices = []
            for svc in services:
                devices.append(
                    {
                        "name": svc.friendly_name,
                        "model": svc.model_name,
                        "host": svc.host,
                        "port": svc.port,
                        "uuid": str(svc.uuid),
                        "cast_type": svc.cast_type,
                    }
                )
            devices.sort(key=lambda d: (d["name"] or "").lower())
            return devices
        finally:
            pychromecast.discovery.stop_discovery(browser)

    def disconnect(self) -> None:
        with self._lock:
            if self._cast is not None:
                try:
                    self._cast.disconnect(timeout=2.0)
                except Exception:
                    pass
                self._cast = None
                self._dashcast = None
                self._youtube = None

    def connect(self, host: str | None = None, port: int | None = None, name: str | None = None) -> dict[str, Any]:
        self._require_pychromecast()
        with self._lock:
            if host is not None:
                self.host = host.strip()
            if port is not None:
                self.port = int(port)
            if name is not None:
                self.name = name.strip()

            if not self.host:
                raise ValueError("연결할 Nest 기기의 IP 주소를 입력하거나 탐색에서 선택해 주세요.")

            self.disconnect()

            cast = pychromecast.get_chromecast_from_host(
                (self.host, self.port, None, None, self.name or None),
                tries=2,
                retry_wait=0.5,
                timeout=6.0,
            )
            cast.wait(timeout=6.0)
            dashcast = DashCastController()
            youtube = YouTubeController()
            cast.register_handler(dashcast)
            cast.register_handler(youtube)
            self._cast = cast
            self._dashcast = dashcast
            self._youtube = youtube
            if cast.cast_info and cast.cast_info.friendly_name:
                self.name = cast.cast_info.friendly_name
            return self.status()

    def _ensure_connected(self) -> Any:
        self._require_pychromecast()
        with self._lock:
            if self._cast is not None:
                try:
                    if self._cast.socket_client and self._cast.socket_client.is_connected:
                        return self._cast
                except Exception:
                    pass
            if not self.host:
                raise RuntimeError("Nest 기기가 설정되지 않았습니다. 먼저 기기를 탐색하거나 IP를 연결해 주세요.")
            self.connect()
            return self._cast

    def status(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "available": self.is_available(),
            "tts_available": gTTS is not None,
            "connected": False,
            "host": self.host,
            "port": self.port,
            "name": self.name or None,
            "model": None,
            "volume": None,
            "muted": False,
            "app_name": None,
            "media_state": "IDLE",
            "media_title": None,
            "media_artist": None,
            "media_image": None,
        }
        if not self.is_available() or not self.host:
            return info

        with self._lock:
            cast = self._cast
            if cast is None:
                try:
                    self.connect()
                    cast = self._cast
                except Exception as exc:
                    info["error"] = str(exc)
                    return info

            try:
                if not (cast.socket_client and cast.socket_client.is_connected):
                    self.connect()
                    cast = self._cast
            except Exception as exc:
                info["error"] = str(exc)
                return info

            info["connected"] = True
            if cast.cast_info:
                info["name"] = cast.cast_info.friendly_name or self.name or None
                info["model"] = cast.cast_info.model_name or None

            cs = cast.status
            if cs is not None:
                info["volume"] = round(float(cs.volume_level) * 100)
                info["muted"] = bool(cs.volume_muted)
                info["app_name"] = cs.display_name or None

            mc = cast.media_controller
            if mc is not None and mc.status is not None:
                ms = mc.status
                info["media_state"] = ms.player_state or "IDLE"
                info["media_title"] = ms.title or None
                info["media_artist"] = ms.artist or None
                if ms.images:
                    info["media_image"] = ms.images[0].url

            return info

    def set_volume(self, level: int) -> dict[str, Any]:
        cast = self._ensure_connected()
        clamped = max(0, min(100, int(level)))
        cast.set_volume(clamped / 100.0)
        time.sleep(0.15)
        return self.status()

    def adjust_volume(self, action: str) -> dict[str, Any]:
        cast = self._ensure_connected()
        act = action.strip().lower()
        if act == "up":
            cast.volume_up(0.05)
        elif act == "down":
            cast.volume_down(0.05)
        elif act == "mute":
            cast.set_volume_muted(True)
        elif act == "unmute":
            cast.set_volume_muted(False)
        elif act == "toggle_mute":
            muted = bool(cast.status.volume_muted) if cast.status else False
            cast.set_volume_muted(not muted)
        else:
            raise ValueError(f"지원하지 않는 볼륨 동작입니다: {action}")
        time.sleep(0.15)
        return self.status()

    def media_action(self, action: str) -> dict[str, Any]:
        cast = self._ensure_connected()
        mc = cast.media_controller
        act = action.strip().lower()
        if act == "play":
            mc.play()
        elif act == "pause":
            mc.pause()
        elif act == "playpause":
            state = (mc.status.player_state or "") if mc.status else ""
            if state == "PLAYING":
                mc.pause()
            else:
                mc.play()
        elif act == "stop":
            mc.stop()
        elif act == "quit":
            cast.quit_app()
        else:
            raise ValueError(f"지원하지 않는 미디어 동작입니다: {action}")
        time.sleep(0.2)
        return self.status()

    def play_url(self, url: str, content_type: str = "", title: str = "로컬 미디어") -> dict[str, Any]:
        cleaned = url.strip()
        if not cleaned:
            raise ValueError("재생할 URL이 비어 있습니다.")
        mime = content_type.strip() or guess_content_type(cleaned)
        cast = self._ensure_connected()
        mc = cast.media_controller
        mc.play_media(cleaned, mime, title=title)
        mc.block_until_active(timeout=6.0)
        return {"ok": True, "url": cleaned, "content_type": mime, "title": title}

    def generate_tts(self, text: str, lang: str = "ko") -> str:
        if gTTS is None:
            raise RuntimeError("gTTS 패키지가 설치되어 있지 않습니다. `pip install gTTS`로 설치해 주세요.")
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("읽을 텍스트가 비어 있습니다.")
        buf = io.BytesIO()
        gTTS(text=cleaned, lang=lang or "ko").write_to_fp(buf)
        data = buf.getvalue()
        token = uuid.uuid4().hex
        with self._lock:
            self._tts_cache[token] = data
            while len(self._tts_cache) > MAX_TTS_CACHE:
                self._tts_cache.popitem(last=False)
        return token

    def get_tts_audio(self, token: str) -> bytes | None:
        with self._lock:
            return self._tts_cache.get(token)

    def speak_tts(self, text: str, base_url: str, lang: str = "ko") -> dict[str, Any]:
        token = self.generate_tts(text, lang=lang)
        audio_url = f"{base_url.rstrip('/')}/api/nest/tts/{token}.mp3"
        self.play_url(audio_url, content_type="audio/mpeg", title=f"TTS: {text.strip()[:30]}")
        return {"ok": True, "text": text.strip(), "lang": lang, "audio_url": audio_url}

    # --- Nest Hub 액정 디스플레이 기능 ---

    def cast_webpage(self, url: str, force: bool = True, reload_seconds: int = 0) -> dict[str, Any]:
        cleaned = url.strip()
        if not cleaned:
            raise ValueError("띄울 웹 페이지 URL이 비어 있습니다.")
        if not re.match(r"^https?://", cleaned, re.IGNORECASE):
            cleaned = f"https://{cleaned}"
        self._ensure_connected()
        self._dashcast.load_url(cleaned, force=bool(force), reload_seconds=max(0, int(reload_seconds)))
        return {"ok": True, "url": cleaned, "force": bool(force)}

    def create_board(self, title: str, message: str, theme: str = "dark") -> str:
        if not message or not message.strip():
            raise ValueError("화면에 표시할 내용을 입력해 주세요.")
        page = render_board_html(title=title, message=message, theme=theme)
        token = uuid.uuid4().hex
        with self._lock:
            self._board_cache[token] = page
            while len(self._board_cache) > MAX_BOARD_CACHE:
                self._board_cache.popitem(last=False)
        return token

    def get_board_html(self, token: str) -> str | None:
        with self._lock:
            return self._board_cache.get(token)

    def show_board(self, title: str, message: str, base_url: str, theme: str = "dark") -> dict[str, Any]:
        token = self.create_board(title=title, message=message, theme=theme)
        board_url = f"{base_url.rstrip('/')}/api/nest/board/{token}"
        self.cast_webpage(board_url, force=True)
        return {"ok": True, "board_url": board_url, "title": title, "theme": theme}

    def store_media(self, data: bytes, filename: str, content_type: str = "") -> tuple[str, str]:
        if not data:
            raise ValueError("업로드된 파일 데이터가 비어 있습니다.")
        mime = content_type.strip() or guess_content_type(filename, fallback="application/octet-stream")
        token = uuid.uuid4().hex
        with self._lock:
            self._media_cache[token] = (data, mime)
            while len(self._media_cache) > MAX_MEDIA_CACHE:
                self._media_cache.popitem(last=False)
        return token, mime

    def get_stored_media(self, token: str) -> tuple[bytes, str] | None:
        with self._lock:
            return self._media_cache.get(token)

    def cast_uploaded_media(
        self, data: bytes, filename: str, base_url: str, content_type: str = ""
    ) -> dict[str, Any]:
        token, mime = self.store_media(data=data, filename=filename, content_type=content_type)
        media_url = f"{base_url.rstrip('/')}/api/nest/media/{token}"
        self.play_url(media_url, content_type=mime, title=filename or "업로드 미디어")
        return {"ok": True, "media_url": media_url, "content_type": mime, "filename": filename}

    def play_youtube(self, url_or_id: str) -> dict[str, Any]:
        video_id = extract_youtube_id(url_or_id)
        self._ensure_connected()
        self._youtube.play_video(video_id)
        return {"ok": True, "video_id": video_id}
