"""Unit tests for server/pc_control.py (mocked socket & urllib, zero LAN access)."""

from __future__ import annotations

import io
import json
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

SERVER_DIR = str(Path(__file__).resolve().parent.parent / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

import pc_control  # noqa: E402
from pc_control import PCController, normalize_mac, send_wol  # noqa: E402


class _FakeHTTPResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestMacAndWol(unittest.TestCase):
    def test_normalize_mac_accepts_common_formats(self) -> None:
        self.assertEqual(normalize_mac("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(normalize_mac("AA:BB:CC:DD:EE:FF"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(normalize_mac("aabb.ccdd.eeff"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(normalize_mac("  0123456789ab  "), "01:23:45:67:89:AB")

    def test_normalize_mac_rejects_invalid_values(self) -> None:
        for bad in ("", "AA:BB:CC", "ZZ:BB:CC:DD:EE:FF", "AA:BB:CC:DD:EE:FF:00"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize_mac(bad)

    def test_send_wol_builds_exact_magic_packet_and_targets(self) -> None:
        fake_sock = mock.MagicMock()
        fake_sock.__enter__.return_value = fake_sock

        with mock.patch("pc_control.socket.socket", return_value=fake_sock) as mock_sock_cls:
            res = send_wol("aa-bb-cc-dd-ee-ff", host_hint="192.0.2.50", port=9)

        mock_sock_cls.assert_called_once_with(socket.AF_INET, socket.SOCK_DGRAM)
        fake_sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        expected_packet = b"\xff" * 6 + bytes.fromhex("AABBCCDDEEFF") * 16
        self.assertEqual(len(expected_packet), 102)
        self.assertEqual(fake_sock.sendto.call_count, 2)
        sent_calls = fake_sock.sendto.call_args_list
        self.assertEqual(sent_calls[0][0], (expected_packet, ("255.255.255.255", 9)))
        self.assertEqual(sent_calls[1][0], (expected_packet, ("192.0.2.255", 9)))

        self.assertTrue(res["ok"])
        self.assertEqual(res["mac"], "AA:BB:CC:DD:EE:FF")
        self.assertEqual(res["targets"], ["255.255.255.255:9", "192.0.2.255:9"])

    def test_send_wol_raises_when_all_broadcasts_fail(self) -> None:
        fake_sock = mock.MagicMock()
        fake_sock.__enter__.return_value = fake_sock
        fake_sock.sendto.side_effect = OSError("network unreachable")

        with mock.patch("pc_control.socket.socket", return_value=fake_sock):
            with self.assertRaises(RuntimeError):
                send_wol("AA:BB:CC:DD:EE:FF")


class TestPCController(unittest.TestCase):
    def test_request_sends_bearer_token_and_json_payload(self) -> None:
        pc = PCController(host="192.0.2.30", port=8766, mac="AA:BB:CC:DD:EE:FF", token="my-tok")
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["method"] = req.get_method()
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured["body"] = json.loads(req.data.decode("utf-8")) if req.data else None
            captured["timeout"] = timeout
            return _FakeHTTPResponse(b'{"ok": true, "volume": 50, "muted": false}')

        with mock.patch("pc_control.urllib.request.urlopen", side_effect=fake_urlopen):
            res = pc.volume(level=50)

        self.assertEqual(res, {"ok": True, "volume": 50, "muted": False})
        self.assertEqual(captured["url"], "http://192.0.2.30:8766/api/volume")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["headers"].get("authorization"), "Bearer my-tok")
        self.assertEqual(captured["headers"].get("accept"), "application/json")
        self.assertEqual(captured["body"], {"level": 50})

    def test_status_without_host_or_token_makes_no_network_call(self) -> None:
        with mock.patch("pc_control.urllib.request.urlopen") as mock_open:
            st_no_host = PCController(host="", token="tok").status()
            self.assertFalse(st_no_host["online"])
            self.assertIn("IP", st_no_host["error"])

            st_no_tok = PCController(host="192.0.2.30", token="").status()
            self.assertFalse(st_no_tok["online"])
            self.assertIn("토큰", st_no_tok["error"])

            mock_open.assert_not_called()

    def test_status_online_and_offline_handling(self) -> None:
        pc = PCController(host="192.0.2.30", token="tok")
        with mock.patch(
            "pc_control.urllib.request.urlopen",
            return_value=_FakeHTTPResponse(b'{"ok": true, "hostname": "WIN-PC"}'),
        ):
            st = pc.status()
        self.assertTrue(st["online"])
        self.assertEqual(st["hostname"], "WIN-PC")
        self.assertTrue(st["token_set"])

        with mock.patch(
            "pc_control.urllib.request.urlopen",
            side_effect=urllib.error.URLError("refused"),
        ):
            st_off = pc.status()
        self.assertTrue(st_off["ok"])
        self.assertFalse(st_off["online"])
        self.assertIn("연결할 수 없습니다", st_off["error"])

    def test_request_error_handling(self) -> None:
        pc = PCController(host="192.0.2.30", token="tok")

        err_401 = urllib.error.HTTPError(
            "http://192.0.2.30:8766/api/power",
            401,
            "Unauthorized",
            {},
            io.BytesIO(json.dumps({"ok": False, "error": "bad token"}).encode()),
        )
        with mock.patch("pc_control.urllib.request.urlopen", side_effect=err_401):
            with self.assertRaises(RuntimeError) as ctx:
                pc.power("lock")
        self.assertIn("401", str(ctx.exception))
        self.assertIn("bad token", str(ctx.exception))

        with mock.patch("pc_control.urllib.request.urlopen", side_effect=TimeoutError("timeout")):
            with self.assertRaises(RuntimeError) as ctx:
                pc.media("playpause")
        self.assertIn("시간 초과", str(ctx.exception))

    def test_controller_wol_and_input_methods(self) -> None:
        pc_no_mac = PCController(host="192.0.2.30", token="tok", mac="")
        with self.assertRaises(RuntimeError):
            pc_no_mac.wol()

        pc = PCController(host="192.0.2.30", token="tok", mac="AA:BB:CC:DD:EE:FF")
        with mock.patch.object(pc, "_request", return_value={"ok": True}) as mock_req:
            pc.mouse("move", dx=10, dy=-5)
            mock_req.assert_called_with(
                "POST",
                "/api/input/mouse",
                {"action": "move", "dx": 10, "dy": -5, "button": "left"},
                timeout=1.5,
            )

            pc.key("c", modifiers=["ctrl", "  "])
            mock_req.assert_called_with(
                "POST",
                "/api/input/key",
                {"key": "c", "modifiers": ["ctrl"]},
                timeout=2.0,
            )

            pc.type_text("hello", enter=True)
            mock_req.assert_called_with(
                "POST",
                "/api/input/text",
                {"text": "hello", "enter": True},
                timeout=3.0,
            )


if __name__ == "__main__":
    unittest.main()
