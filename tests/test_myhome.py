"""Unit tests for server/myhome.py (pure stdlib, no LAN or real config.json access)."""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from email.message import Message
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SERVER_DIR = str(Path(__file__).resolve().parent.parent / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

import myhome  # noqa: E402


class TestEnvHelpers(unittest.TestCase):
    def test_env_str_fallback_on_missing_or_empty(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(myhome._env_str("SHIELD_HOST", "192.168.1.10"), "192.168.1.10")
            self.assertEqual(myhome._env_str("SHIELD_HOST", None), "")

        with mock.patch.dict(os.environ, {"SHIELD_HOST": "", "OTHER": "   \t  "}, clear=True):
            self.assertEqual(myhome._env_str("SHIELD_HOST", "fallback"), "fallback")
            self.assertEqual(myhome._env_str("OTHER", "fallback"), "fallback")

    def test_env_str_uses_trimmed_non_empty_value(self) -> None:
        with mock.patch.dict(os.environ, {"SHIELD_HOST": "  10.0.0.5  "}, clear=True):
            self.assertEqual(myhome._env_str("SHIELD_HOST", "192.168.1.10"), "10.0.0.5")

    def test_env_int_fallback_on_missing_or_empty(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(myhome._env_int("WEB_PORT", 8765), 8765)

        with mock.patch.dict(os.environ, {"WEB_PORT": "", "KODI_PORT": "   "}, clear=True):
            self.assertEqual(myhome._env_int("WEB_PORT", 8765), 8765)
            self.assertEqual(myhome._env_int("KODI_PORT", 8080), 8080)

    def test_env_int_parses_trimmed_integer_and_rejects_invalid(self) -> None:
        with mock.patch.dict(os.environ, {"WEB_PORT": " 9000 ", "BAD": "abc"}, clear=True):
            self.assertEqual(myhome._env_int("WEB_PORT", 8765), 9000)
            with self.assertRaises(ValueError):
                myhome._env_int("BAD", 8765)


class TestConfigResolutionAndPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name)
        self.example_path = self.root / "config.example.json"
        self.example_data = {"host": "10.1.2.3", "port": 5555, "kodi_port": 8080}
        self.example_path.write_text(json.dumps(self.example_data), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _patch_paths(self, env: dict[str, str], example_path: Path | None = None):
        ex = example_path if example_path is not None else self.example_path
        sentinel = self.root / "__initial_sentinel__.json"
        return mock.patch.multiple(
            myhome,
            BASE_DIR=self.root,
            CONFIG_EXAMPLE_PATH=ex,
            _INITIAL_CONFIG_PATH=sentinel,
            CONFIG_PATH=sentinel,
        ), mock.patch.dict(os.environ, env, clear=True)

    def test_config_path_precedence_and_auto_init(self) -> None:
        custom_cfg = self.root / "custom" / "my.json"
        data_dir = self.root / "data_dir"
        p_mod, p_env = self._patch_paths(
            {"CONFIG_PATH": str(custom_cfg), "DATA_DIR": str(data_dir)}
        )
        with p_mod, p_env:
            self.assertEqual(myhome._resolve_config_path(), custom_cfg)
            loaded = myhome.load_config()
            self.assertEqual(loaded, self.example_data)
            self.assertTrue(custom_cfg.exists())
            self.assertFalse((data_dir / "config.json").exists())

    def test_data_dir_auto_init_and_atomic_save(self) -> None:
        data_dir = self.root / "app_data"
        target = data_dir / "config.json"
        p_mod, p_env = self._patch_paths({"DATA_DIR": str(data_dir)})
        with p_mod, p_env:
            self.assertEqual(myhome._resolve_config_path(), target)
            loaded = myhome.load_config()
            self.assertEqual(loaded["host"], "10.1.2.3")
            self.assertTrue(target.exists())

            myhome.save_config({"host": "10.9.9.9", "pc_host": "10.9.9.10"})
            reloaded = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(reloaded["host"], "10.9.9.9")
            self.assertEqual(reloaded["pc_host"], "10.9.9.10")
            self.assertEqual(reloaded["kodi_port"], 8080)
            self.assertFalse(target.with_name("config.json.tmp").exists())

    def test_bare_metal_fallback_prefers_data_config_when_present(self) -> None:
        p_mod, p_env = self._patch_paths({})
        with p_mod, p_env:
            # Neither exists -> defaults to <BASE_DIR>/config.json
            self.assertEqual(myhome._resolve_config_path(), self.root / "config.json")

            # Once <BASE_DIR>/data/config.json exists, it takes precedence over root config.json
            data_cfg = self.root / "data" / "config.json"
            data_cfg.parent.mkdir(parents=True, exist_ok=True)
            data_cfg.write_text(json.dumps({"host": "10.0.0.22"}), encoding="utf-8")
            self.assertEqual(myhome._resolve_config_path(), data_cfg)
            self.assertEqual(myhome.load_config()["host"], "10.0.0.22")

    def test_missing_example_uses_builtin_defaults(self) -> None:
        missing_example = self.root / "nonexistent.example.json"
        data_dir = self.root / "empty_data"
        p_mod, p_env = self._patch_paths({"DATA_DIR": str(data_dir)}, example_path=missing_example)
        with p_mod, p_env:
            loaded = myhome.load_config()
            self.assertEqual(loaded, {"host": myhome.DEFAULT_HOST, "port": myhome.DEFAULT_PORT})
            self.assertTrue((data_dir / "config.json").exists())

    def test_atomic_write_falls_back_on_os_replace_error(self) -> None:
        target = self.root / "fallback" / "config.json"
        p_mod, p_env = self._patch_paths({"CONFIG_PATH": str(target)})
        with p_mod, p_env:
            with mock.patch("myhome.os.replace", side_effect=OSError("EXDEV")):
                myhome.save_config({"host": "10.2.3.4"})
            saved = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(saved["host"], "10.2.3.4")
            self.assertFalse(target.with_name("config.json.tmp").exists())

    def test_load_config_survives_readonly_write_error(self) -> None:
        target = self.root / "ro" / "config.json"
        p_mod, p_env = self._patch_paths({"CONFIG_PATH": str(target)})
        with p_mod, p_env:
            with mock.patch("myhome._write_config_atomic", side_effect=PermissionError("read-only")):
                loaded = myhome.load_config()
            self.assertEqual(loaded, self.example_data)


class TestShieldADB(unittest.TestCase):
    def test_device_state_and_status_when_adb_missing(self) -> None:
        adb = myhome.ShieldADB("192.0.2.10", 5555)
        with mock.patch("myhome.find_adb", side_effect=FileNotFoundError("adb not found")):
            self.assertEqual(adb.device_state(), "adb_unavailable")
            st = adb.status()
            self.assertEqual(st["state"], "adb_unavailable")
            self.assertFalse(st["connected"])
            self.assertEqual(st["serial"], "192.0.2.10:5555")
            self.assertIsNone(st["model"])
            self.assertIsNone(st["wakefulness"])
            self.assertIsNone(st["foreground_app"])

    def test_device_state_parses_devices_output(self) -> None:
        adb = myhome.ShieldADB("192.0.2.10", 5555)
        adb._adb = "adb"
        connected_proc = subprocess.CompletedProcess(
            ["adb", "devices"], 0, stdout="List of devices attached\n192.0.2.10:5555\tdevice\n", stderr=""
        )
        with mock.patch("myhome.subprocess.run", return_value=connected_proc):
            self.assertEqual(adb.device_state(), "device")

        empty_proc = subprocess.CompletedProcess(
            ["adb", "devices"], 0, stdout="List of devices attached\n\n", stderr=""
        )
        with mock.patch("myhome.subprocess.run", return_value=empty_proc):
            self.assertEqual(adb.device_state(), "disconnected")

    def test_send_key_accepts_valid_presets_and_keycodes(self) -> None:
        adb = myhome.ShieldADB("192.0.2.10", 5555)
        adb._adb = "adb"
        ok_proc = subprocess.CompletedProcess(["adb"], 0, stdout="", stderr="")

        with mock.patch.object(adb, "ensure_connected") as mock_conn, mock.patch(
            "myhome.subprocess.run", return_value=ok_proc
        ) as mock_run:
            res_preset = adb.send_key("home")
            self.assertEqual(res_preset, {"ok": True, "key": "home", "keycode": "KEYCODE_HOME"})
            mock_run.assert_called_with(
                ["adb", "-s", "192.0.2.10:5555", "shell", "input", "keyevent", "KEYCODE_HOME"],
                capture_output=True,
                text=True,
                timeout=5.0,
                encoding="utf-8",
                errors="replace",
            )

            res_raw = adb.send_key("KEYCODE_VOLUME_UP")
            self.assertEqual(res_raw["keycode"], "KEYCODE_VOLUME_UP")

            res_num = adb.send_key("24")
            self.assertEqual(res_num["keycode"], "24")
            self.assertEqual(mock_conn.call_count, 3)

    def test_send_key_rejects_injection_and_invalid_keys(self) -> None:
        adb = myhome.ShieldADB("192.0.2.10", 5555)
        bad_keys = [
            "",
            "   ",
            "KEYCODE_HOME; rm -rf /",
            "home && id",
            "$(whoami)",
            "24 | cat /etc/passwd",
            "KEYCODE_HOME`reboot`",
            "unknown_key",
        ]
        with mock.patch("myhome.subprocess.run") as mock_run:
            for bad in bad_keys:
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        adb.send_key(bad)
            mock_run.assert_not_called()

    def test_launch_app_accepts_presets_and_valid_packages(self) -> None:
        adb = myhome.ShieldADB("192.0.2.10", 5555)
        adb._adb = "adb"
        ok_proc = subprocess.CompletedProcess(["adb"], 0, stdout="Events injected: 1", stderr="")

        with mock.patch.object(adb, "ensure_connected"), mock.patch(
            "myhome.subprocess.run", return_value=ok_proc
        ) as mock_run:
            res = adb.launch_app("youtube")
            self.assertTrue(res["ok"])
            self.assertEqual(res["package"], "com.google.android.youtube.tv")
            cmd = mock_run.call_args[0][0]
            self.assertEqual(
                cmd,
                [
                    "adb",
                    "-s",
                    "192.0.2.10:5555",
                    "shell",
                    "monkey",
                    "-p",
                    "com.google.android.youtube.tv",
                    "-c",
                    "android.intent.category.LEANBACK_LAUNCHER",
                    "1",
                ],
            )

            res_pkg = adb.launch_app("com.example.my_app.v2")
            self.assertEqual(res_pkg["package"], "com.example.my_app.v2")

    def test_launch_app_rejects_shell_metacharacters(self) -> None:
        adb = myhome.ShieldADB("192.0.2.10", 5555)
        bad_pkgs = [
            "",
            "com.example.app; reboot",
            "com.example.app && id",
            "com.example.app|sh",
            "com.example.$(id)",
            "com.example.`id`",
            "com/example/app",
            "com.example app",
        ]
        with mock.patch("myhome.subprocess.run") as mock_run:
            for bad in bad_pkgs:
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        adb.launch_app(bad)
            mock_run.assert_not_called()


class TestHandlerReadJson(unittest.TestCase):
    def _make_handler_instance(self, body: bytes, content_length: str | None = None):
        handler_cls = myhome.make_handler(
            controller=mock.Mock(),
            nest=mock.Mock(),
            atv=mock.Mock(),
            pc=mock.Mock(),
            kodi=mock.Mock(),
        )
        handler = object.__new__(handler_cls)
        headers = Message()
        if content_length is not None:
            headers["Content-Length"] = content_length
        else:
            headers["Content-Length"] = str(len(body))
        handler.headers = headers
        handler.rfile = io.BytesIO(body)
        return handler

    def test_read_json_valid_payload(self) -> None:
        handler = self._make_handler_instance(b'{"key": "home", "count": 2}')
        self.assertEqual(handler._read_json(), {"key": "home", "count": 2})

    def test_read_json_empty_body_returns_empty_dict(self) -> None:
        handler = self._make_handler_instance(b"", content_length="0")
        self.assertEqual(handler._read_json(), {})

    def test_read_json_rejects_exceeding_max_body_bytes(self) -> None:
        over = str(myhome.MAX_JSON_BODY_BYTES + 1)
        handler = self._make_handler_instance(b"{}", content_length=over)
        with self.assertRaises(ValueError) as ctx:
            handler._read_json()
        self.assertIn("너무 큽니다", str(ctx.exception))

    def test_read_json_rejects_negative_content_length(self) -> None:
        handler = self._make_handler_instance(b"{}", content_length="-5")
        with self.assertRaises(ValueError):
            handler._read_json()

    def test_read_json_invalid_json_raises_decode_error(self) -> None:
        handler = self._make_handler_instance(b"{invalid json")
        with self.assertRaises(json.JSONDecodeError):
            handler._read_json()


def _start_test_server(auth_token: str = ""):
    controller = mock.Mock()
    controller.status.return_value = {
        "host": "192.0.2.10",
        "port": 5555,
        "serial": "192.0.2.10:5555",
        "state": "disconnected",
        "connected": False,
        "model": None,
        "wakefulness": None,
        "foreground_app": None,
    }
    controller.send_key.return_value = {"ok": True, "key": "home", "keycode": "KEYCODE_HOME"}

    atv = mock.Mock()
    atv.is_connected = False
    atv.status.return_value = {"connected": False}

    nest = mock.Mock()
    nest.get_tts_audio.return_value = b"ID3-mock-mp3"
    nest.get_board_html.return_value = "<html><body>board</body></html>"
    nest.get_stored_media.return_value = (b"\x89PNG\r\n\x1a\n", "image/png")

    base_handler = myhome.make_handler(
        controller=controller,
        nest=nest,
        atv=atv,
        pc=mock.Mock(),
        kodi=mock.Mock(),
        auth_token=auth_token,
    )

    class QuietHandler(base_handler):
        def log_message(self, fmt: str, *args) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port, thread, controller


class TestStaticFileServing(unittest.TestCase):
    def setUp(self) -> None:
        self.server, self.port, self.thread, _ = _start_test_server()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)

    def _get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3.0)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            body = resp.read()
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, body
        finally:
            conn.close()

    def test_serves_index_css_and_js_with_expected_headers(self) -> None:
        status, headers, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn(b"/styles.css", body)

        status, headers, body = self._get("/styles.css")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"), "text/css; charset=utf-8")
        self.assertEqual(headers.get("cache-control"), "no-cache")
        self.assertGreater(len(body), 0)

        status, headers, body = self._get("/js/core.js")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"), "application/javascript; charset=utf-8")
        self.assertEqual(headers.get("cache-control"), "no-cache")
        self.assertGreater(len(body), 0)

    def test_rejects_path_traversal_and_missing_static_files(self) -> None:
        traversal_paths = [
            "/js/../../server/myhome.py",
            "/%2e%2e/config.json",
            "/js/..%5c..%5cserver%5cmyhome.py",
            "/js/core.js%00.css",
        ]
        for bad_path in traversal_paths:
            with self.subTest(path=bad_path):
                status, _, _ = self._get(bad_path)
                self.assertEqual(status, 403)

        status, _, _ = self._get("/js/missing.js")
        self.assertEqual(status, 404)


class TestOptionalAuth(unittest.TestCase):
    def test_is_request_authorized_unit_cases(self) -> None:
        # Empty token disables authentication
        self.assertTrue(myhome.is_request_authorized({}, ""))
        self.assertTrue(myhome.is_request_authorized({}, "   "))

        secret = "my-super-secret"

        # Bearer (case-insensitive scheme)
        self.assertTrue(
            myhome.is_request_authorized({"Authorization": f"Bearer {secret}"}, secret)
        )
        self.assertTrue(
            myhome.is_request_authorized({"Authorization": f"bearer   {secret}"}, secret)
        )
        self.assertTrue(
            myhome.is_request_authorized({"authorization": f"BEARER {secret}"}, secret)
        )

        # X-MyHome-Token
        self.assertTrue(
            myhome.is_request_authorized({"X-MyHome-Token": secret}, secret)
        )
        self.assertTrue(
            myhome.is_request_authorized({"x-myhome-token": f" {secret} "}, secret)
        )

        # Basic (user:token and token:)
        basic_user_pass = base64.b64encode(f"alice:{secret}".encode("utf-8")).decode("ascii")
        self.assertTrue(
            myhome.is_request_authorized({"Authorization": f"Basic {basic_user_pass}"}, secret)
        )
        basic_user_only = base64.b64encode(f"{secret}:".encode("utf-8")).decode("ascii")
        self.assertTrue(
            myhome.is_request_authorized({"Authorization": f"Basic {basic_user_only}"}, secret)
        )

        # Rejected cases
        basic_no_colon = base64.b64encode(secret.encode("utf-8")).decode("ascii")
        basic_wrong = base64.b64encode(b"alice:wrong").decode("ascii")
        rejected = [
            {},
            {"Authorization": "Bearer wrong"},
            {"Authorization": "Bearer "},
            {"X-MyHome-Token": "wrong"},
            {"Authorization": f"Digest {secret}"},
            {"Authorization": "Basic !!!not-base64!!!"},
            {"Authorization": f"Basic {basic_no_colon}"},
            {"Authorization": f"Basic {basic_wrong}"},
        ]
        for hdrs in rejected:
            with self.subTest(headers=hdrs):
                self.assertFalse(myhome.is_request_authorized(hdrs, secret))

    def _request(
        self,
        port: int,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def test_server_auth_disabled_by_default(self) -> None:
        server, port, thread, _ = _start_test_server(auth_token="")
        try:
            status, _, raw = self._request(port, "GET", "/api/status")
            self.assertEqual(status, 200)
            data = json.loads(raw.decode("utf-8"))
            self.assertIs(data["auth_enabled"], False)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)

    def test_server_auth_enabled_enforces_api_and_exempts_static_and_nest(self) -> None:
        secret = "tok-9f8e7d6c"
        server, port, thread, controller = _start_test_server(auth_token=secret)
        try:
            # Unauthorized GET /api/status and POST /api/key
            for method, path, body in (
                ("GET", "/api/status", None),
                ("POST", "/api/key", b'{"key":"home"}'),
            ):
                with self.subTest(method=method, path=path):
                    status, hdrs, raw = self._request(port, method, path, body=body)
                    self.assertEqual(status, 401)
                    self.assertEqual(hdrs.get("www-authenticate"), 'Bearer realm="myHome"')
                    self.assertEqual(
                        json.loads(raw.decode("utf-8")),
                        {"ok": False, "error": "unauthorized"},
                    )
            controller.send_key.assert_not_called()

            # Authorized via Bearer, X-MyHome-Token, Basic
            basic_up = base64.b64encode(f"user:{secret}".encode("utf-8")).decode("ascii")
            basic_u = base64.b64encode(f"{secret}:".encode("utf-8")).decode("ascii")
            auth_variants = [
                {"Authorization": f"Bearer {secret}"},
                {"X-MyHome-Token": secret},
                {"Authorization": f"Basic {basic_up}"},
                {"Authorization": f"Basic {basic_u}"},
            ]
            for auth_hdr in auth_variants:
                with self.subTest(auth=auth_hdr):
                    status, _, raw = self._request(port, "GET", "/api/status", headers=auth_hdr)
                    self.assertEqual(status, 200)
                    text = raw.decode("utf-8")
                    self.assertNotIn(secret, text)
                    data = json.loads(text)
                    self.assertIs(data["auth_enabled"], True)

            # Authorized POST /api/key succeeds
            status, _, raw = self._request(
                port,
                "POST",
                "/api/key",
                headers={
                    "Authorization": f"Bearer {secret}",
                    "Content-Type": "application/json",
                },
                body=b'{"key":"home"}',
            )
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(raw.decode("utf-8"))["ok"])

            # Static UI routes are not blocked by 401
            for static_path in ("/", "/styles.css"):
                status, _, _ = self._request(port, "GET", static_path)
                self.assertEqual(status, 200)

            # Nest Hub direct-fetch GET callbacks are not blocked by 401
            for nest_path, expected_ct in (
                ("/api/nest/tts/sample.mp3", "audio/mpeg"),
                ("/api/nest/board/sample", "text/html"),
                ("/api/nest/media/sample", "image/png"),
            ):
                with self.subTest(nest_path=nest_path):
                    status, hdrs, _ = self._request(port, "GET", nest_path)
                    self.assertEqual(status, 200)
                    self.assertIn(expected_ct, hdrs.get("content-type", ""))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
