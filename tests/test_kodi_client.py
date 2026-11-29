"""Unit tests for server/kodi_client.py (mocked urllib transport, zero LAN access)."""

from __future__ import annotations

import base64
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

SERVER_DIR = str(Path(__file__).resolve().parent.parent / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

import kodi_client  # noqa: E402
from kodi_client import KodiClient, KodiError  # noqa: E402


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None):
        self._body = body
        self.headers = headers or {"Content-Type": "application/json"}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestKodiHelpers(unittest.TestCase):
    def test_time_conversions(self) -> None:
        self.assertEqual(
            kodi_client._kodi_time_to_seconds({"hours": 1, "minutes": 2, "seconds": 3}),
            3723,
        )
        self.assertEqual(kodi_client._kodi_time_to_seconds(None), 0)
        self.assertEqual(
            kodi_client._seconds_to_kodi_time(3723),
            {"hours": 1, "minutes": 2, "seconds": 3, "milliseconds": 0},
        )
        self.assertEqual(
            kodi_client._seconds_to_kodi_time(-10),
            {"hours": 0, "minutes": 0, "seconds": 0, "milliseconds": 0},
        )

    def test_format_version_and_normalize_stream(self) -> None:
        self.assertEqual(kodi_client._format_version({"major": 21, "minor": 1}), "21.1")
        self.assertEqual(kodi_client._format_version({"major": 21}), "21")
        self.assertEqual(kodi_client._format_version("invalid"), "")

        self.assertIsNone(kodi_client._normalize_stream({"language": "eng"}))
        self.assertEqual(
            kodi_client._normalize_stream(
                {"index": 1, "language": "kor", "name": "Korean", "codec": "eac3", "channels": 6}
            ),
            {"index": 1, "language": "kor", "name": "Korean", "codec": "eac3", "channels": 6},
        )


class TestKodiClientTransport(unittest.TestCase):
    def test_rpc_formats_jsonrpc_request_and_basic_auth(self) -> None:
        client = KodiClient(host="192.0.2.20", port=8080, user="kodi", password="secret")
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["method"] = req.get_method()
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _FakeHTTPResponse(json.dumps({"jsonrpc": "2.0", "id": 1, "result": "pong"}).encode())

        with mock.patch("kodi_client.urllib.request.urlopen", side_effect=fake_urlopen):
            res = client.rpc("JSONRPC.Ping", {"foo": "bar"}, timeout=2.5)

        self.assertEqual(res, "pong")
        self.assertEqual(captured["url"], "http://192.0.2.20:8080/jsonrpc")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(
            captured["body"],
            {"jsonrpc": "2.0", "id": 1, "method": "JSONRPC.Ping", "params": {"foo": "bar"}},
        )
        expected_auth = "Basic " + base64.b64encode(b"kodi:secret").decode("ascii")
        self.assertEqual(captured["headers"].get("authorization"), expected_auth)
        self.assertEqual(captured["timeout"], 2.5)

    def test_rpc_uses_fallback_host_and_omits_auth_when_empty(self) -> None:
        client = KodiClient(host="", fallback_host="192.0.2.21", user="", password="")
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            return _FakeHTTPResponse(b'{"jsonrpc":"2.0","id":1,"result":"ok"}')

        with mock.patch("kodi_client.urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertEqual(client.rpc("JSONRPC.Ping"), "ok")

        self.assertEqual(captured["url"], "http://192.0.2.21:8080/jsonrpc")
        self.assertNotIn("authorization", captured["headers"])

    def test_rpc_raises_on_missing_host(self) -> None:
        client = KodiClient(host="", fallback_host="")
        with self.assertRaises(KodiError):
            client.rpc("JSONRPC.Ping")

    def test_rpc_handles_jsonrpc_error_object(self) -> None:
        client = KodiClient(host="192.0.2.20")
        err_body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found."}}
        ).encode()
        with mock.patch(
            "kodi_client.urllib.request.urlopen", return_value=_FakeHTTPResponse(err_body)
        ):
            with self.assertRaises(KodiError) as ctx:
                client.rpc("Unknown.Method")
        self.assertIn("-32601", str(ctx.exception))
        self.assertIn("Method not found", str(ctx.exception))

    def test_rpc_handles_invalid_json_response(self) -> None:
        client = KodiClient(host="192.0.2.20")
        with mock.patch(
            "kodi_client.urllib.request.urlopen", return_value=_FakeHTTPResponse(b"not-json")
        ):
            with self.assertRaises(KodiError):
                client.rpc("JSONRPC.Ping")

    def test_rpc_handles_http_and_connection_errors(self) -> None:
        client = KodiClient(host="192.0.2.20")

        err_401 = urllib.error.HTTPError(
            "http://192.0.2.20:8080/jsonrpc", 401, "Unauthorized", {}, io.BytesIO(b"")
        )
        with mock.patch("kodi_client.urllib.request.urlopen", side_effect=err_401):
            with self.assertRaises(KodiError) as ctx:
                client.rpc("JSONRPC.Ping")
        self.assertIn("401", str(ctx.exception))

        err_500 = urllib.error.HTTPError(
            "http://192.0.2.20:8080/jsonrpc", 500, "Server Error", {}, io.BytesIO(b"boom")
        )
        with mock.patch("kodi_client.urllib.request.urlopen", side_effect=err_500):
            with self.assertRaises(KodiError) as ctx:
                client.rpc("JSONRPC.Ping")
        self.assertIn("500", str(ctx.exception))

        with mock.patch(
            "kodi_client.urllib.request.urlopen",
            side_effect=urllib.error.URLError("Connection refused"),
        ):
            with self.assertRaises(KodiError):
                client.rpc("JSONRPC.Ping")

        with mock.patch("kodi_client.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(KodiError):
                client.rpc("JSONRPC.Ping")


class TestKodiClientMethods(unittest.TestCase):
    def test_status_unconfigured_and_connection_failure(self) -> None:
        unconf = KodiClient(host="")
        st = unconf.status()
        self.assertTrue(st["ok"])
        self.assertFalse(st["connected"])
        self.assertIn("호스트", st["error"])

        client = KodiClient(host="192.0.2.20")
        with mock.patch.object(client, "rpc", side_effect=KodiError("unreachable")):
            st_fail = client.status()
        self.assertTrue(st_fail["ok"])
        self.assertFalse(st_fail["connected"])
        self.assertIn("unreachable", st_fail["error"])

    def test_status_with_active_player(self) -> None:
        client = KodiClient(host="192.0.2.20")
        responses = {
            "JSONRPC.Ping": "pong",
            "Application.GetProperties": {
                "name": "Kodi",
                "version": {"major": 21, "minor": 0},
                "volume": 80,
                "muted": False,
            },
            "Player.GetActivePlayers": [{"playerid": 1, "type": "video"}],
            "Player.GetItem": {
                "item": {
                    "title": "Demo Movie",
                    "thumbnail": "image://movie.jpg/",
                    "duration": 5400,
                }
            },
            "Player.GetProperties": {
                "time": {"hours": 0, "minutes": 10, "seconds": 0},
                "totaltime": {"hours": 1, "minutes": 30, "seconds": 0},
                "percentage": 11.111,
                "speed": 1,
                "canseek": True,
                "subtitleenabled": True,
                "subtitles": [{"index": 0, "language": "kor", "name": "Korean"}],
                "currentsubtitle": {"index": 0, "language": "kor", "name": "Korean"},
                "audiostreams": [{"index": 0, "language": "eng", "name": "English", "channels": 6}],
                "currentaudiostream": {"index": 0, "language": "eng", "name": "English", "channels": 6},
            },
        }
        with mock.patch.object(client, "rpc", side_effect=lambda m, *a, **kw: responses[m]):
            st = client.status()

        self.assertTrue(st["connected"])
        self.assertEqual(st["version"], "21.0")
        self.assertTrue(st["playing"])
        self.assertFalse(st["paused"])
        self.assertEqual(st["time_sec"], 600)
        self.assertEqual(st["total_sec"], 5400)
        self.assertEqual(st["item"]["title"], "Demo Movie")
        self.assertIn("/api/kodi/thumb?path=", st["item"]["thumb_url"])
        self.assertEqual(len(st["subtitles"]), 1)
        self.assertEqual(len(st["audio_streams"]), 1)

    def test_player_control_and_seek_variants(self) -> None:
        client = KodiClient(host="192.0.2.20")
        calls: list[tuple[str, dict | None]] = []

        def fake_rpc(method, params=None, timeout=3.0):
            calls.append((method, params))
            if method == "Player.GetActivePlayers":
                return [{"playerid": 1, "type": "video"}]
            return {"speed": 0}

        with mock.patch.object(client, "rpc", side_effect=fake_rpc):
            self.assertTrue(client.player_control("playpause")["ok"])
            self.assertTrue(client.player_control("seek", 150)["ok"])
            self.assertTrue(client.player_control("seek", "smallforward")["ok"])
            self.assertTrue(client.player_control("seek", {"seconds": 90})["ok"])
            with self.assertRaises(KodiError):
                client.player_control("seek", {"step": "invalid"})
            with self.assertRaises(KodiError):
                client.player_control("unknown_action")

        seek_calls = [p for m, p in calls if m == "Player.Seek"]
        self.assertEqual(seek_calls[0]["value"], {"percentage": 100.0})
        self.assertEqual(seek_calls[1]["value"], {"step": "smallforward"})
        self.assertEqual(
            seek_calls[2]["value"],
            {"time": {"hours": 0, "minutes": 1, "seconds": 30, "milliseconds": 0}},
        )

    def test_set_volume_notify_open_item_and_channels(self) -> None:
        client = KodiClient(host="192.0.2.20")
        with mock.patch.object(client, "rpc", return_value=100) as mock_rpc:
            client.set_volume(level=120)
            mock_rpc.assert_called_with("Application.SetVolume", {"volume": 100})

            client.set_volume(action="mute")
            mock_rpc.assert_called_with("Application.SetMute", {"mute": "toggle"})

            with self.assertRaises(KodiError):
                client.set_volume()

            client.notify("", "Hello", displaytime=100, image="unknown")
            mock_rpc.assert_called_with(
                "GUI.ShowNotification",
                {"title": "myHome", "message": "Hello", "displaytime": 1500, "image": "info"},
            )

            client.open_item(url="https://example.com/stream.m3u8")
            mock_rpc.assert_called_with("Player.Open", {"item": {"file": "https://example.com/stream.m3u8"}})

            with self.assertRaises(KodiError):
                client.open_item()

        with mock.patch.object(client, "rpc", side_effect=KodiError("PVR disabled")):
            self.assertEqual(client.get_channels(), [])


if __name__ == "__main__":
    unittest.main()
