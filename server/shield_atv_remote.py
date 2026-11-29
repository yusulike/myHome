#!/usr/bin/env python3
"""NVIDIA Shield Android TV Remote v2 고속 키 제어 모듈 (백그라운드 asyncio 브리지)."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

try:
    from androidtvremote2 import AndroidTVRemote, CannotConnect, InvalidAuth
except ImportError:
    AndroidTVRemote = None  # type: ignore[assignment]
    CannotConnect = Exception  # type: ignore[assignment,misc]
    InvalidAuth = Exception  # type: ignore[assignment,misc]

try:
    from zeroconf import IPVersion, ServiceBrowser, ServiceListener, Zeroconf
except ImportError:
    IPVersion = None  # type: ignore[assignment]
    ServiceBrowser = None  # type: ignore[assignment]
    ServiceListener = object  # type: ignore[assignment,misc]
    Zeroconf = None  # type: ignore[assignment]


def discover_android_tvs(timeout: float = 3.5) -> list[dict[str, Any]]:
    """mDNS(_androidtvremote2._tcp.local. 및 보조 _googlecast._tcp.local.)로 LAN 내 Android TV/Shield를 탐색합니다."""
    if Zeroconf is None or ServiceBrowser is None:
        raise RuntimeError("zeroconf 패키지가 설치되어 있지 않습니다.")

    found: dict[str, dict[str, Any]] = {}
    lock = threading.Lock()

    class _Listener(ServiceListener):  # type: ignore[misc]
        def add_service(self, zc: Any, service_type: str, name: str) -> None:
            self._record(zc, service_type, name)

        def update_service(self, zc: Any, service_type: str, name: str) -> None:
            self._record(zc, service_type, name)

        def remove_service(self, zc: Any, service_type: str, name: str) -> None:
            pass

        def _record(self, zc: Any, service_type: str, name: str) -> None:
            try:
                info = zc.get_service_info(service_type, name, timeout=1500)
                if not info:
                    return
                addrs = info.parsed_addresses(IPVersion.V4Only) if IPVersion else info.parsed_addresses()
                if not addrs:
                    return
                host = addrs[0]
                props: dict[str, str] = {}
                for k, v in (info.properties or {}).items():
                    ks = k.decode("utf-8", errors="ignore") if isinstance(k, bytes) else str(k)
                    vs = v.decode("utf-8", errors="ignore") if isinstance(v, bytes) else str(v)
                    props[ks] = vs

                if service_type == "_androidtvremote2._tcp.local.":
                    display = name.split("._androidtvremote2", 1)[0].strip() or host
                    entry = {
                        "name": display,
                        "host": host,
                        "port": info.port or 6466,
                        "model": props.get("md") or "Android TV",
                        "source": "remote_v2",
                    }
                    with lock:
                        found[host] = entry
                elif service_type == "_googlecast._tcp.local.":
                    model = props.get("md", "")
                    if not any(tok in model.upper() for tok in ("SHIELD", "ANDROID TV", "GOOGLE TV", "CHROMECAST")):
                        return
                    display = props.get("fn") or name.split("._googlecast", 1)[0].strip() or host
                    with lock:
                        if host not in found:
                            found[host] = {
                                "name": display,
                                "host": host,
                                "port": 6466,
                                "model": model or "Android TV",
                                "source": "cast",
                            }
            except Exception:
                pass

    zc = Zeroconf()
    try:
        listener = _Listener()
        ServiceBrowser(zc, "_androidtvremote2._tcp.local.", listener)
        ServiceBrowser(zc, "_googlecast._tcp.local.", listener)
        time.sleep(max(1.0, float(timeout)))
    finally:
        try:
            zc.close()
        except Exception:
            pass

    return sorted(found.values(), key=lambda d: (d["source"] != "remote_v2", d["name"].lower()))


class ShieldATVRemote:
    """Android TV Remote v2 상시 연결·PIN 페어링·고속 키 입력을 담당합니다."""

    def __init__(self, host: str, cert_dir: Path, client_name: str = "myHome Remote"):
        self.host = host.strip()
        self.client_name = client_name
        self.cert_dir = cert_dir
        self.cert_file = cert_dir / "cert.pem"
        self.key_file = cert_dir / "key.pem"

        self._lock = threading.RLock()
        self._remote: Any = None
        self._connected = False
        self._pairing = False
        self._last_error: str | None = None

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="atv-remote-loop", daemon=True)
        self._thread.start()

    @staticmethod
    def is_available() -> bool:
        return AndroidTVRemote is not None

    @property
    def is_connected(self) -> bool:
        return self._connected and self._remote is not None

    @property
    def has_certs(self) -> bool:
        return self.cert_file.exists() and self.key_file.exists()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coro: Any, timeout: float = 10.0) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    def _require_lib(self) -> None:
        if AndroidTVRemote is None:
            raise RuntimeError(
                "androidtvremote2 패키지가 설치되어 있지 않습니다. "
                "`pip install androidtvremote2`로 설치해 주세요."
            )

    def _on_is_available_changed(self, is_available: bool) -> None:
        self._connected = bool(is_available)
        if is_available:
            self._last_error = None

    def _on_invalid_auth(self) -> None:
        self._connected = False
        self._last_error = "인증이 만료되었습니다. 다시 페어링해 주세요."

    def _make_remote(self) -> Any:
        self.cert_dir.mkdir(parents=True, exist_ok=True)
        remote = AndroidTVRemote(
            client_name=self.client_name,
            certfile=str(self.cert_file),
            keyfile=str(self.key_file),
            host=self.host,
            loop=self._loop,
            enable_ime=True,
            enable_voice=False,
        )
        remote.add_is_available_updated_callback(self._on_is_available_changed)
        return remote

    def set_host(self, host: str) -> None:
        cleaned = host.strip()
        if cleaned and cleaned != self.host:
            self.host = cleaned
            self.disconnect()

    def disconnect(self) -> None:
        if self._remote is not None:
            try:
                self._loop.call_soon_threadsafe(self._remote.disconnect)
            except Exception:
                pass
        self._remote = None
        self._connected = False
        self._pairing = False

    def try_auto_connect(self) -> None:
        """저장된 인증서가 있으면 백그라운드에서 조용히 연결을 시도합니다."""
        if not self.is_available() or not self.host or not self.has_certs:
            return
        threading.Thread(target=self._safe_connect_bg, daemon=True).start()

    def _safe_connect_bg(self) -> None:
        try:
            self.connect()
        except Exception:
            pass

    def connect(self, host: str | None = None) -> dict[str, Any]:
        self._require_lib()
        if host is not None and host.strip():
            self.host = host.strip()
        if not self.host:
            raise ValueError("Shield IP 주소가 설정되지 않았습니다.")
        if not self.has_certs:
            raise RuntimeError("아직 페어링되지 않았습니다. 먼저 '페어링 시작'을 눌러 TV의 PIN을 입력해 주세요.")

        async def _do_connect() -> None:
            if self._remote is not None:
                self._remote.disconnect()
            remote = self._make_remote()
            await remote.async_connect()
            remote.keep_reconnecting(invalid_auth_callback=self._on_invalid_auth)
            self._remote = remote
            self._connected = True
            self._pairing = False
            self._last_error = None

        try:
            self._submit(_do_connect(), timeout=8.0)
        except InvalidAuth as exc:
            self._connected = False
            self._last_error = "인증 실패: TV에서 다시 페어링해 주세요."
            raise RuntimeError(self._last_error) from exc
        except CannotConnect as exc:
            self._connected = False
            self._last_error = f"Shield({self.host}:6466)에 연결할 수 없습니다."
            raise RuntimeError(self._last_error) from exc
        except Exception as exc:
            self._connected = False
            self._last_error = str(exc)
            raise

        return self.status()

    def start_pairing(self, host: str | None = None) -> dict[str, Any]:
        self._require_lib()
        if host is not None and host.strip():
            self.host = host.strip()
        if not self.host:
            raise ValueError("Shield IP 주소를 입력해 주세요.")

        async def _do_start() -> None:
            if self._remote is not None:
                self._remote.disconnect()
            remote = self._make_remote()
            await remote.async_generate_cert_if_missing()
            await remote.async_start_pairing()
            self._remote = remote
            self._connected = False
            self._pairing = True
            self._last_error = None

        try:
            self._submit(_do_start(), timeout=8.0)
        except Exception as exc:
            self._pairing = False
            self._last_error = f"페어링 시작 실패: {exc}"
            raise RuntimeError(self._last_error) from exc

        return {"ok": True, "pairing": True, "host": self.host}

    def finish_pairing(self, pin_code: str) -> dict[str, Any]:
        self._require_lib()
        code = pin_code.strip().upper()
        if not code:
            raise ValueError("TV 화면에 표시된 6자리 PIN 코드를 입력해 주세요.")
        if self._remote is None or not self._pairing:
            raise RuntimeError("진행 중인 페어링이 없습니다. 먼저 '페어링 시작'을 눌러주세요.")

        async def _do_finish() -> None:
            await self._remote.async_finish_pairing(code)
            self._pairing = False
            await self._remote.async_connect()
            self._remote.keep_reconnecting(invalid_auth_callback=self._on_invalid_auth)
            self._connected = True
            self._last_error = None

        try:
            self._submit(_do_finish(), timeout=10.0)
        except InvalidAuth as exc:
            self._pairing = False
            self._connected = False
            self._last_error = "PIN 코드가 일치하지 않습니다. 다시 시도해 주세요."
            raise RuntimeError(self._last_error) from exc
        except Exception as exc:
            self._pairing = False
            self._connected = False
            self._last_error = f"페어링 완료 실패: {exc}"
            raise RuntimeError(self._last_error) from exc

        return {"ok": True, **self.status()}

    def send_key(self, keycode: str) -> bool:
        """Remote v2가 연결되어 있으면 즉시 키를 전송하고 True를 반환합니다."""
        if not self.is_connected:
            return False

        async def _do_send() -> None:
            self._remote.send_key_command(keycode)

        try:
            self._submit(_do_send(), timeout=2.0)
            return True
        except Exception as exc:
            self._last_error = str(exc)
            return False

    def status(self) -> dict[str, Any]:
        remote = self._remote
        return {
            "available": self.is_available(),
            "host": self.host,
            "has_certs": self.has_certs,
            "connected": self.is_connected,
            "pairing": self._pairing,
            "is_on": getattr(remote, "is_on", None) if self.is_connected else None,
            "current_app": getattr(remote, "current_app", None) if self.is_connected else None,
            "device_info": getattr(remote, "device_info", None) if self.is_connected else None,
            "last_error": self._last_error,
        }

    def close(self) -> None:
        self.disconnect()
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:
            pass
