# myHome 시스템 아키텍처

myHome은 가정 내 LAN 환경에 있는 **NVIDIA Shield TV**, **Google Nest Hub (2세대)**, **Windows PC**를 하나의 웹 UI(`web/index.html`)와 CLI로 통합 제어하기 위한 경량 홈 리모컨 시스템입니다.

---

## 1. 전체 구성도

```mermaid
flowchart LR
    USER["브라우저 / 스마트폰"] -->|"HTTPS (NPM 리버스 프록시)"| SRV["myHome 웹 서버\n(myhome.py, :8765)"]
    SRV -->|"Android TV Remote v2\n(TLS 6466 / 6467)"| SHIELD["NVIDIA Shield TV\n(192.168.1.10)"]
    SRV -->|"ADB over TCP\n(5555)"| SHIELD
    SRV -->|"Google Cast / DashCast\n(8009)"| NEST["Google Nest Hub\n(192.168.1.20)"]
    NEST -.->|"TTS MP3 / 알림판 HTML / 업로드 미디어\n(HTTP :8765)"| SRV
    SRV -->|"HTTP/1.1 JSON REST\n(Bearer 인증, :8766)"| PC["Windows PC\n(myhome-pc-agent.exe)"]
    SRV -->|"Wake-on-LAN\n(UDP Broadcast :9)"| PC
```

---

## 2. 핵심 컴포넌트

| 컴포넌트 | 파일/경로 | 역할 | 주요 의존성 |
|---|---|---|---|
| **통합 웹 서버 & CLI** | `server/myhome.py` | `ThreadingHTTPServer` 기반 HTTP 서버, `/api/*` 라우팅, Shield ADB CLI | Python 3.11+ 표준 라이브러리, `adb` |
| **Kodi JSON-RPC 클라이언트** | `server/kodi_client.py` | Kodi HTTP JSON-RPC(`:8080`) 상태·재생·자막/오디오·OSD·PVR 채널 제어 | Python 표준 라이브러리 (`urllib`) |
| **Shield 고속 리모컨** | `server/shield_atv_remote.py` | Android TV Remote v2 상시 연결 및 저지연 키 입력 | `androidtvremote2` |
| **Nest Hub 제어** | `server/nest_cast.py` | mDNS 기기 탐색, 볼륨·미디어·YouTube·DashCast 알림판·TTS 방송 | `pychromecast`, `gTTS` |
| **PC 제어 클라이언트** | `server/pc_control.py` | Wake-on-LAN 매직 패킷 전송 및 PC 에이전트 REST 클라이언트 | Python 표준 라이브러리 (`socket`, `urllib`) |
| **웹 리모컨 UI** | `web/` (`index.html`, `styles.css`, `js/`) | 모듈형 SPA (Shield / Kodi / Nest / PC 뷰 전환, 상단 상태 필) | Vanilla HTML/CSS/JS |
| **Windows PC 에이전트** | `pc-agent/` | 초경량(~520KB) Rust 네이티브 Win32 GUI + 트레이 + CLI + HTTP 서버 | `windows`, `tiny_http`, `sysinfo`, `serde` |
| **Kodi 애드온** | `kodi/addons/` | Shield TV Kodi용 커스텀 애드온 (`coupangm`, `boritvm`) | Kodi Python 3 |

---

## 3. 기기별 통신 프로토콜 설계

### 3.1 NVIDIA Shield TV (Hybrid: Remote v2 + ADB)
- **고속 키 입력**: `androidtvremote2`를 백그라운드 `asyncio` 루프로 상시 유지해 D-Pad/미디어/볼륨 키를 지연 없이 전송합니다.
- **자동 폴백**: Remote v2가 미연결 상태이거나 `force_adb: true`인 경우 자동으로 기존 ADB(`input keyevent`)로 폴백합니다.
- **고급/개발 기능**: 화면 캡처(`exec-out screencap -p`), 텍스트 입력(`input text`), 앱 목록(`pm list packages`), 실행 중 앱 조회(`dumpsys`), 셸 명령은 ADB를 사용합니다.
- **인증서**: Remote v2 최초 1회 PIN 페어링 시 생성되는 TLS 인증서/키는 `.atv_certs/`에 저장됩니다.

### 3.2 Google Nest Hub (2세대)
- **로컬 Cast 제어**: `PyChromecast`로 포트 `8009`에 연결해 볼륨, 음소거, 미디어 재생 제어, YouTube 재생을 수행합니다.
- **역방향 미디어 스트리밍**:
  - **TTS 음성 방송**: `gTTS`로 메모리 MP3를 생성하고 `/api/nest/tts/<token>.mp3`로 서빙하여 Nest가 직접 재생합니다.
  - **알림판 / 웹 캐스팅**: 실시간 시계가 포함된 HTML(`/api/nest/board/<token>`) 또는 외부 URL을 `DashCast`로 표시합니다.
  - **로컬 파일 캐스팅**: 최대 20MB 이미지·영상·오디오를 메모리에 임시 저장 후 `/api/nest/media/<token>`으로 스트리밍합니다.
- **네트워크 요구사항**: Nest가 웹 서버로 역접속해야 하므로 웹 서버는 반드시 `0.0.0.0`에 바인드(Docker의 경우 `network_mode: host`)해야 합니다.

### 3.3 Windows PC (WoL + Rust HTTP REST 에이전트)
- **오프라인 깨우기**: MAC 주소 기반 102바이트 매직 패킷(`0xFF * 6 + MAC * 16`)을 `255.255.255.255:9` 및 서브넷 브로드캐스트(`192.168.1.255:9`)로 UDP 전송합니다.
- **온라인 제어**: Windows PC에서 상시 실행되는 `myhome-pc-agent.exe`가 `:8766`에서 HTTP/1.1 JSON REST API를 제공합니다.
- **초경량 설계**: Electron/Python 런타임 없이 순수 Win32 API(`windows` 크레이트)와 `opt-level = "z"`, `lto = true`, `strip = true` 옵션으로 단일 바이너리 약 520KB로 빌드됩니다.

---

## 4. 디렉터리 구조

```text
myHome/
├── server/
│   ├── myhome.py              # 통합 웹 서버(0.0.0.0:8765) & Shield ADB CLI
│   ├── kodi_client.py         # Kodi JSON-RPC HTTP API(:8080) 클라이언트
│   ├── shield_atv_remote.py   # Android TV Remote v2 비동기 클라이언트
│   ├── nest_cast.py           # Google Cast / DashCast / gTTS 컨트롤러
│   └── pc_control.py          # Wake-on-LAN & PC 에이전트 REST 클라이언트
├── web/
│   ├── index.html             # 통합 웹 리모컨 UI 마크업 (Shield / Kodi / Nest / PC)
│   ├── styles.css             # 공통 다크 테마 및 컴포넌트 스타일
│   └── js/
│       ├── core.js            # API 래퍼, 토스트, 대시보드/뷰/탭 전환
│       ├── shield.js          # NVIDIA Shield TV 제어 & 키보드 단축키
│       ├── kodi.js            # Kodi JSON-RPC 재생/자막/오디오/PVR 제어
│       ├── nest.js            # Google Nest Hub 제어 & 파일 드래그앤드롭
│       ├── pc.js              # Windows PC 제어 & 터치패드/키보드
│       └── app.js             # 초기 로드 및 주기적 폴링 부트스트랩
├── pc-agent/                  # Windows용 초경량 Rust PC 에이전트
│   ├── Cargo.toml
│   └── src/
│       ├── main.rs            # CLI 엔트리포인트 & 실행 모드 분기
│       ├── config.rs          # 설정(%APPDATA%), CSPRNG 토큰 생성, 앱 프리셋
│       ├── autostart.rs       # Windows 레지스트리 로그인 자동 실행
│       ├── actions.rs         # Core Audio, SendInput, 전원, 클립보드, sysinfo
│       ├── server.rs          # tiny_http REST 서버 & 상수시간 토큰 검증
│       └── gui.rs             # 순수 Win32 상태 창 & 시스템 트레이 아이콘
├── kodi/addons/               # NVIDIA Shield TV용 Kodi 커스텀 애드온
│   ├── plugin.video.coupangm/ # CoupangPlay MINI
│   └── plugin.video.boritvm/  # BORITV MINI (M3U/EPG helper)
├── docs/                      # 기술 문서
├── Dockerfile                 # 홈서버 컨테이너 이미지 정의
├── docker-compose.yml         # host 네트워크 + 환경변수 + 볼륨 마운트
├── requirements.txt           # Python 의존성
├── config.example.json        # 런타임 기기 연결 설정 예시 (복사해 config.json 생성)
└── myhome.bat                 # Windows 로컬 실행 래퍼
```

---

## 5. 보안 설계

- **상수 시간 토큰 비교**: PC 에이전트(`server.rs`)는 `Authorization: Bearer <token>` 또는 `X-Agent-Token` 헤더를 `ct_eq()` 상수 시간 비교로 검증합니다. (`/api/health` 제외 모든 엔드포인트 인증 필수)
- **CSPRNG 토큰 발급**: 최초 실행 시 Windows `BCryptGenRandom`으로 24바이트(48자리 hex) 랜덤 토큰을 자동 생성하여 `%APPDATA%\myhome-pc-agent\agent_config.json`에 저장합니다.
- **네트워크 격리**: Windows 방화벽에서 TCP `8766`은 로컬 LAN 서브넷(`192.168.1.0/24`) 인바운드만 허용하고 외부 인터넷에 직접 노출하지 않습니다.
- **민감 파일 제외**: `.atv_certs/`, `.adb_keys/`, `pc-agent/target/`, 토큰 파일은 `.gitignore` 및 `.dockerignore`로 관리합니다.
