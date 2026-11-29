#!/usr/bin/env python3
"""Kodi JSON-RPC HTTP API (:8080/jsonrpc) client using Python stdlib only."""

from __future__ import annotations

import base64
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_KODI_PORT = 8080
DEFAULT_KODI_USER = "kodi"
DEFAULT_KODI_PASSWORD = ""


class KodiError(RuntimeError):
    """Raised when a Kodi JSON-RPC or HTTP call fails."""


def _kodi_time_to_seconds(t: Any) -> int:
    if not isinstance(t, dict):
        return 0
    hours = int(t.get("hours", 0) or 0)
    minutes = int(t.get("minutes", 0) or 0)
    seconds = int(t.get("seconds", 0) or 0)
    return max(0, hours * 3600 + minutes * 60 + seconds)


def _seconds_to_kodi_time(total_seconds: float) -> dict[str, int]:
    sec = max(0, int(round(total_seconds)))
    hours, rem = divmod(sec, 3600)
    minutes, seconds = divmod(rem, 60)
    return {"hours": hours, "minutes": minutes, "seconds": seconds, "milliseconds": 0}


def _format_version(ver: Any) -> str:
    if not isinstance(ver, dict):
        return ""
    major = ver.get("major")
    minor = ver.get("minor")
    if major is None:
        return ""
    if minor is None:
        return str(major)
    return f"{major}.{minor}"


def _normalize_stream(stream: Any) -> dict[str, Any] | None:
    if not isinstance(stream, dict) or "index" not in stream:
        return None
    item: dict[str, Any] = {
        "index": int(stream.get("index", 0)),
        "language": str(stream.get("language") or ""),
        "name": str(stream.get("name") or ""),
    }
    if "codec" in stream and stream["codec"]:
        item["codec"] = str(stream["codec"])
    if "channels" in stream and stream["channels"]:
        item["channels"] = int(stream["channels"])
    return item


class KodiClient:
    def __init__(
        self,
        host: str = "",
        port: int = DEFAULT_KODI_PORT,
        user: str = DEFAULT_KODI_USER,
        password: str = DEFAULT_KODI_PASSWORD,
        fallback_host: str = "",
    ):
        self._lock = threading.RLock()
        self.host = (host or "").strip()
        self.fallback_host = (fallback_host or "").strip()
        self.port = int(port or DEFAULT_KODI_PORT)
        self.user = DEFAULT_KODI_USER if user is None else str(user).strip()
        self.password = "" if password is None else str(password)

    @property
    def effective_host(self) -> str:
        with self._lock:
            return self.host or self.fallback_host

    def set_fallback_host(self, host: str) -> None:
        with self._lock:
            self.fallback_host = (host or "").strip()

    def update_config(
        self,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        password: str | None = None,
        fallback_host: str | None = None,
    ) -> None:
        with self._lock:
            if host is not None:
                self.host = str(host).strip()
            if fallback_host is not None:
                self.fallback_host = str(fallback_host).strip()
            if port is not None:
                port_str = str(port).strip()
                self.port = int(port_str) if port_str else DEFAULT_KODI_PORT
            if user is not None:
                self.user = str(user).strip()
            if password is not None:
                self.password = str(password)

    def _auth_headers(self) -> dict[str, str]:
        with self._lock:
            user = self.user
            password = self.password
        if user or password:
            raw = f"{user}:{password}".encode("utf-8")
            encoded = base64.b64encode(raw).decode("ascii")
            return {"Authorization": f"Basic {encoded}"}
        return {}

    def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float = 3.0,
    ) -> Any:
        with self._lock:
            host = self.host or self.fallback_host
            port = self.port
        if not host:
            raise KodiError("Kodi 호스트 IP가 설정되지 않았습니다.")

        url = f"http://{host}:{port}/jsonrpc"
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params if params is not None else {},
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            **self._auth_headers(),
        }
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise KodiError("Kodi 인증 실패 (401): 사용자명/비밀번호를 확인해 주세요.") from exc
            detail = exc.read().decode("utf-8", errors="replace").strip()
            raise KodiError(f"Kodi HTTP 오류 ({exc.code}): {detail or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise KodiError(f"Kodi에 연결할 수 없습니다 ({host}:{port}): {exc.reason}") from exc
        except TimeoutError as exc:
            raise KodiError(f"Kodi 응답 시간 초과 ({host}:{port})") from exc
        except OSError as exc:
            raise KodiError(f"Kodi 네트워크 오류 ({host}:{port}): {exc}") from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise KodiError(f"Kodi JSON-RPC 응답 파싱 실패: {exc}") from exc

        if not isinstance(data, dict):
            raise KodiError("Kodi JSON-RPC 응답 형식이 올바르지 않습니다.")
        if "error" in data and data["error"]:
            err = data["error"]
            if isinstance(err, dict):
                code = err.get("code")
                msg = err.get("message") or str(err)
                raise KodiError(f"Kodi RPC 오류 ({code}): {msg}")
            raise KodiError(f"Kodi RPC 오류: {err}")

        return data.get("result")

    def _get_active_player(self, timeout: float = 2.5) -> tuple[int, str]:
        players = self.rpc("Player.GetActivePlayers", timeout=timeout)
        if not isinstance(players, list) or not players:
            raise KodiError("현재 재생 중인 Kodi 플레이어가 없습니다.")
        first = players[0]
        return int(first["playerid"]), str(first.get("type") or "")

    def status(self) -> dict[str, Any]:
        with self._lock:
            host = self.host or self.fallback_host
            port = self.port
            user = self.user
            has_password = bool(self.password)

        base: dict[str, Any] = {
            "ok": True,
            "host": host,
            "port": port,
            "user": user,
            "has_password": has_password,
        }
        if not host:
            return {**base, "connected": False, "error": "Kodi 호스트 IP가 설정되지 않았습니다."}

        try:
            self.rpc("JSONRPC.Ping", timeout=2.0)
            app_props = self.rpc(
                "Application.GetProperties",
                {"properties": ["volume", "muted", "version", "name"]},
                timeout=2.0,
            )
            if not isinstance(app_props, dict):
                app_props = {}

            result: dict[str, Any] = {
                **base,
                "connected": True,
                "name": str(app_props.get("name") or "Kodi"),
                "version": _format_version(app_props.get("version")),
                "volume": int(app_props.get("volume", 0) or 0),
                "muted": bool(app_props.get("muted", False)),
                "playing": False,
                "paused": False,
                "player_id": None,
                "player_type": "",
                "item": None,
                "time_sec": 0,
                "total_sec": 0,
                "percentage": 0.0,
                "speed": 0,
                "can_seek": False,
                "can_repeat": False,
                "can_shuffle": False,
                "subtitle_enabled": False,
                "current_subtitle": None,
                "subtitles": [],
                "current_audio": None,
                "audio_streams": [],
            }

            players = self.rpc("Player.GetActivePlayers", timeout=2.0)
            if isinstance(players, list) and players:
                first = players[0]
                pid = int(first["playerid"])
                ptype = str(first.get("type") or "")

                item_res = self.rpc(
                    "Player.GetItem",
                    {
                        "playerid": pid,
                        "properties": [
                            "title",
                            "showtitle",
                            "season",
                            "episode",
                            "artist",
                            "album",
                            "thumbnail",
                            "fanart",
                            "file",
                            "duration",
                            "channel",
                            "channelnumber",
                        ],
                    },
                    timeout=2.0,
                )
                props_res = self.rpc(
                    "Player.GetProperties",
                    {
                        "playerid": pid,
                        "properties": [
                            "time",
                            "totaltime",
                            "percentage",
                            "speed",
                            "subtitles",
                            "currentsubtitle",
                            "subtitleenabled",
                            "audiostreams",
                            "currentaudiostream",
                            "canseek",
                            "canrepeat",
                            "canshuffle",
                        ],
                    },
                    timeout=2.0,
                )

                raw_item = item_res.get("item", {}) if isinstance(item_res, dict) else {}
                if not isinstance(raw_item, dict):
                    raw_item = {}
                if not isinstance(props_res, dict):
                    props_res = {}

                thumb = str(raw_item.get("thumbnail") or raw_item.get("fanart") or "")
                thumb_url = (
                    f"/api/kodi/thumb?path={urllib.parse.quote(thumb, safe='')}"
                    if thumb
                    else ""
                )

                time_sec = _kodi_time_to_seconds(props_res.get("time"))
                total_sec = _kodi_time_to_seconds(props_res.get("totaltime"))
                if total_sec <= 0 and raw_item.get("duration"):
                    total_sec = int(raw_item.get("duration") or 0)
                speed = int(props_res.get("speed", 0) or 0)
                percentage = round(float(props_res.get("percentage", 0.0) or 0.0), 2)

                subtitles = [
                    s
                    for s in (_normalize_stream(x) for x in (props_res.get("subtitles") or []))
                    if s is not None
                ]
                audio_streams = [
                    s
                    for s in (_normalize_stream(x) for x in (props_res.get("audiostreams") or []))
                    if s is not None
                ]

                result.update(
                    {
                        "playing": speed != 0,
                        "paused": speed == 0,
                        "player_id": pid,
                        "player_type": ptype,
                        "item": {
                            "title": str(raw_item.get("title") or raw_item.get("label") or ""),
                            "showtitle": str(raw_item.get("showtitle") or ""),
                            "season": int(raw_item.get("season", -1) if raw_item.get("season") is not None else -1),
                            "episode": int(raw_item.get("episode", -1) if raw_item.get("episode") is not None else -1),
                            "artist": raw_item.get("artist") or [],
                            "album": str(raw_item.get("album") or ""),
                            "label": str(raw_item.get("label") or ""),
                            "type": str(raw_item.get("type") or ptype),
                            "file": str(raw_item.get("file") or ""),
                            "channel": str(raw_item.get("channel") or ""),
                            "channelnumber": raw_item.get("channelnumber"),
                            "thumbnail": thumb,
                            "thumb_url": thumb_url,
                        },
                        "time_sec": time_sec,
                        "total_sec": total_sec,
                        "percentage": percentage,
                        "speed": speed,
                        "can_seek": bool(props_res.get("canseek", False)),
                        "can_repeat": bool(props_res.get("canrepeat", False)),
                        "can_shuffle": bool(props_res.get("canshuffle", False)),
                        "subtitle_enabled": bool(props_res.get("subtitleenabled", False)),
                        "current_subtitle": _normalize_stream(props_res.get("currentsubtitle")),
                        "subtitles": subtitles,
                        "current_audio": _normalize_stream(props_res.get("currentaudiostream")),
                        "audio_streams": audio_streams,
                    }
                )

            return result
        except Exception as exc:
            return {**base, "connected": False, "error": str(exc)}

    def player_control(self, action: str, value: Any = None) -> dict[str, Any]:
        act = (action or "").strip().lower()
        pid, _ = self._get_active_player()

        if act == "playpause":
            res = self.rpc("Player.PlayPause", {"playerid": pid})
            return {"ok": True, "action": act, "result": res}
        if act == "stop":
            res = self.rpc("Player.Stop", {"playerid": pid})
            return {"ok": True, "action": act, "result": res}
        if act == "next":
            res = self.rpc("Player.GoTo", {"playerid": pid, "to": "next"})
            return {"ok": True, "action": act, "result": res}
        if act == "prev":
            res = self.rpc("Player.GoTo", {"playerid": pid, "to": "previous"})
            return {"ok": True, "action": act, "result": res}
        if act == "seek":
            seek_val: dict[str, Any]
            valid_steps = ("smallforward", "smallbackward", "bigforward", "bigbackward")
            if isinstance(value, (int, float)):
                seek_val = {"percentage": max(0.0, min(100.0, float(value)))}
            elif isinstance(value, str) and value.strip().lower() in valid_steps:
                seek_val = {"step": value.strip().lower()}
            elif isinstance(value, dict):
                if value.get("step"):
                    step = str(value["step"]).strip().lower()
                    if step not in valid_steps:
                        raise KodiError(f"지원하지 않는 seek step입니다: {step}")
                    seek_val = {"step": step}
                elif value.get("seconds") is not None:
                    seek_val = {"time": _seconds_to_kodi_time(float(value["seconds"]))}
                elif value.get("percentage") is not None:
                    seek_val = {"percentage": max(0.0, min(100.0, float(value["percentage"])))}
                else:
                    raise KodiError("seek 값(percentage, seconds, step 중 하나)을 지정해 주세요.")
            else:
                raise KodiError("올바르지 않은 seek 값입니다.")

            res = self.rpc("Player.Seek", {"playerid": pid, "value": seek_val})
            return {"ok": True, "action": act, "result": res}

        raise KodiError(f"지원하지 않는 플레이어 동작입니다: {action}")

    def set_volume(self, level: int | None = None, action: str | None = None) -> dict[str, Any]:
        if level is not None:
            clamped = max(0, min(100, int(level)))
            res = self.rpc("Application.SetVolume", {"volume": clamped})
            return {"ok": True, "volume": res}

        act = (action or "").strip().lower()
        if act == "up":
            res = self.rpc("Application.SetVolume", {"volume": "increment"})
            return {"ok": True, "action": act, "volume": res}
        if act == "down":
            res = self.rpc("Application.SetVolume", {"volume": "decrement"})
            return {"ok": True, "action": act, "volume": res}
        if act == "mute":
            res = self.rpc("Application.SetMute", {"mute": "toggle"})
            return {"ok": True, "action": act, "muted": res}

        raise KodiError("볼륨 level(0~100) 또는 action(up/down/mute)을 지정해 주세요.")

    def send_text(self, text: str, done: bool = True) -> dict[str, Any]:
        if text is None or str(text) == "":
            raise KodiError("전송할 텍스트가 비어 있습니다.")
        res = self.rpc("Input.SendText", {"text": str(text), "done": bool(done)})
        return {"ok": True, "text": str(text), "done": bool(done), "result": res}

    def set_subtitle(
        self,
        enable: bool | None = None,
        index: int | None = None,
        action: str | None = None,
    ) -> dict[str, Any]:
        pid, _ = self._get_active_player()
        params: dict[str, Any] = {"playerid": pid}

        if index is not None:
            params["subtitle"] = int(index)
            params["enable"] = True if enable is None else bool(enable)
        elif action:
            act = str(action).strip().lower()
            if act not in ("on", "off", "next", "previous"):
                raise KodiError(f"지원하지 않는 자막 동작입니다: {action}")
            params["subtitle"] = act
            if enable is not None:
                params["enable"] = bool(enable)
        elif enable is not None:
            params["subtitle"] = "on" if enable else "off"
        else:
            raise KodiError("자막 설정(enable, index, action 중 하나)을 지정해 주세요.")

        res = self.rpc("Player.SetSubtitle", params)
        return {"ok": True, "result": res}

    def set_audio_stream(
        self,
        index: int | None = None,
        action: str | None = None,
    ) -> dict[str, Any]:
        pid, _ = self._get_active_player()
        stream: Any
        if index is not None:
            stream = int(index)
        elif action:
            act = str(action).strip().lower()
            if act not in ("next", "previous"):
                raise KodiError(f"지원하지 않는 오디오 트랙 동작입니다: {action}")
            stream = act
        else:
            raise KodiError("오디오 트랙 index 또는 action(next/previous)을 지정해 주세요.")

        res = self.rpc("Player.SetAudioStream", {"playerid": pid, "stream": stream})
        return {"ok": True, "result": res}

    def notify(
        self,
        title: str,
        message: str,
        displaytime: int = 5000,
        image: str = "info",
    ) -> dict[str, Any]:
        title_str = str(title or "").strip() or "myHome"
        msg_str = str(message or "").strip()
        if not msg_str:
            raise KodiError("알림 메시지가 비어 있습니다.")
        img = str(image or "info").strip().lower()
        if img not in ("info", "warning", "error"):
            img = "info"
        dt = max(1500, min(30000, int(displaytime or 5000)))
        res = self.rpc(
            "GUI.ShowNotification",
            {
                "title": title_str,
                "message": msg_str,
                "displaytime": dt,
                "image": img,
            },
        )
        return {"ok": True, "result": res}

    def open_item(
        self,
        url: str = "",
        addon_id: str = "",
        channel_id: int | None = None,
        window_path: str = "",
    ) -> dict[str, Any]:
        if channel_id is not None:
            cid = int(channel_id)
            res = self.rpc("Player.Open", {"item": {"channelid": cid}})
            return {"ok": True, "type": "channel", "channel_id": cid, "result": res}

        url_str = str(url or "").strip()
        if url_str:
            res = self.rpc("Player.Open", {"item": {"file": url_str}})
            return {"ok": True, "type": "url", "url": url_str, "result": res}

        win_str = str(window_path or "").strip()
        if win_str:
            res = self.rpc("GUI.ActivateWindow", {"window": "videos", "parameters": [win_str]})
            return {"ok": True, "type": "window", "window_path": win_str, "result": res}

        addon_str = str(addon_id or "").strip()
        if addon_str:
            res = self.rpc("Addons.ExecuteAddon", {"addonid": addon_str})
            return {"ok": True, "type": "addon", "addon_id": addon_str, "result": res}

        raise KodiError("재생할 대상(url, addon_id, channel_id, window_path 중 하나)을 지정해 주세요.")

    def get_channels(self, limit: int = 100) -> list[dict[str, Any]]:
        try:
            res = self.rpc(
                "PVR.GetChannels",
                {
                    "channelgroupid": "alltv",
                    "properties": ["channel", "channelnumber", "broadcastnow", "thumbnail"],
                    "limits": {"start": 0, "end": max(1, int(limit or 100))},
                },
                timeout=3.5,
            )
        except KodiError:
            return []

        if not isinstance(res, dict):
            return []
        raw_channels = res.get("channels") or []
        if not isinstance(raw_channels, list):
            return []

        channels: list[dict[str, Any]] = []
        for ch in raw_channels:
            if not isinstance(ch, dict):
                continue
            thumb = str(ch.get("thumbnail") or "")
            channels.append(
                {
                    "channelid": ch.get("channelid"),
                    "label": str(ch.get("label") or ch.get("channel") or ""),
                    "channel": str(ch.get("channel") or ch.get("label") or ""),
                    "channelnumber": ch.get("channelnumber"),
                    "broadcastnow": ch.get("broadcastnow") if isinstance(ch.get("broadcastnow"), dict) else {},
                    "thumbnail": thumb,
                    "thumb_url": (
                        f"/api/kodi/thumb?path={urllib.parse.quote(thumb, safe='')}"
                        if thumb
                        else ""
                    ),
                }
            )
        return channels

    def fetch_thumbnail(self, image_path: str) -> tuple[bytes, str]:
        img = (image_path or "").strip()
        if not img:
            raise KodiError("이미지 경로가 비어 있습니다.")

        with self._lock:
            host = self.host or self.fallback_host
            port = self.port
        if not host:
            raise KodiError("Kodi 호스트 IP가 설정되지 않았습니다.")

        encoded = urllib.parse.quote(img, safe="")
        url = f"http://{host}:{port}/image/{encoded}"
        req = urllib.request.Request(url, headers=self._auth_headers(), method="GET")

        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = resp.read()
                content_type = resp.headers.get("Content-Type") or "image/jpeg"
                return data, content_type
        except urllib.error.HTTPError as exc:
            raise KodiError(f"Kodi 썸네일 조회 실패 ({exc.code})") from exc
        except urllib.error.URLError as exc:
            raise KodiError(f"Kodi 썸네일 연결 실패: {exc.reason}") from exc
        except TimeoutError as exc:
            raise KodiError("Kodi 썸네일 응답 시간 초과") from exc
        except OSError as exc:
            raise KodiError(f"Kodi 썸네일 네트워크 오류: {exc}") from exc
