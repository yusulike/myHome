# myHome

같은 LAN에 있는 NVIDIA Shield TV, Google Nest Hub(2세대), Windows PC를 웹 브라우저와 CLI에서 제어하는 홈 리모컨입니다.

---

## 시스템 구조

```mermaid
flowchart LR
    UI["브라우저 / 모바일\n(web/index.html)"] -->|"HTTP / HTTPS\n(LAN or NPM)"| SRV["myHome 웹 서버\n(myhome.py, :8765)"]
    SRV -->|"Remote v2 (고속 키)\n+ ADB (캡처·텍스트·앱)\n+ Kodi JSON-RPC (:8080)"| SHIELD["NVIDIA Shield TV\n(5555 / 6466 / 8080)"]
    SRV -->|"Google Cast / DashCast\n(TTS·알림판·미디어)"| NEST["Google Nest Hub\n(8009)"]
    SRV -->|"HTTP REST + Bearer\n+ Wake-on-LAN (UDP 9)"| PC["Windows PC\n(myhome-pc-agent.exe, :8766)"]
```

---

## 주요 기능

| 대상 기기 | 통신 방식 | 지원 기능 |
|---|---|---|
| **NVIDIA Shield TV** | Android TV Remote v2 + ADB + Kodi JSON-RPC (`:8080`) | D-Pad·미디어·볼륨 키 입력(미연결 시 ADB 자동 폴백), 6자리 PIN 페어링, 텍스트 전송, 앱 프리셋 12종 실행, 설치 앱 목록, TV 화면 PNG 캡처, ADB 셸, **Kodi Now Playing·정밀 시크·자막/오디오 트랙 전환·한글 입력·TV 화면 OSD 알림·스트림/애드온/PVR 채널 바로 재생** |
| **Google Nest Hub (2세대)** | Google Cast (`PyChromecast`) + DashCast + `gTTS` | mDNS 기기 탐색, 볼륨·음소거·미디어 제어, 한국어·영어·일본어 TTS 음성 방송, 실시간 시계 포함 알림판 HTML 표시, 웹페이지 캐스팅, YouTube 재생, 로컬 파일 업로드 캐스팅(최대 20MB) |
| **Windows PC** | Wake-on-LAN (UDP 9) + Rust HTTP REST (`:8766`) | 원격 부팅(WoL), CPU/RAM/가동시간 조회, Windows Core Audio 마스터 볼륨·음소거, 전역 미디어 키, 모바일 터치패드 마우스(이동·클릭·스크롤)·키보드/단축키 입력, 화면 잠금·모니터 끄기·절전·종료/재부팅(취소), URL·앱 프리셋 실행, 클립보드 전송 |

Windows PC 에이전트(`myhome-pc-agent.exe`)는 별도 런타임 없이 순수 Win32 API로 빌드되는 단일 실행 파일(약 520KB)이며, GUI 창·시스템 트레이·CLI(`--minimized`, `--headless`, `autostart`)를 모두 지원합니다.

---

## 셋업

### 사전 요구사항
- **로컬 실행** *(선택 — Docker 대신 로컬 실행 시)*: Python 3.11+, Android Platform-Tools(`adb`, Shield 제어 시)
- **홈서버 배포** *(선택 — Docker 배포 시)*: Docker & Docker Compose
- **PC 에이전트 빌드** *(선택 — Windows PC 제어 사용 시)*: Windows + Rustup(`cargo`·`rustc` 포함) + Visual Studio Build Tools(C++)

### 1. 로컬 실행 (Windows / Python)

```powershell
pip install -r requirements.txt
.\myhome.bat web
```

- 웹 접속: `http://127.0.0.1:8765` (같은 Wi-Fi 모바일: `http://<PC_LAN_IP>:8765`)
- Shield CLI 사용 예:
  ```powershell
  .\myhome.bat connect               # Shield ADB 연결
  .\myhome.bat status                # 모델·전원·실행 중 앱 조회
  .\myhome.bat key home              # 홈 키 전송
  .\myhome.bat key up up ok          # 연속 키 입력
  .\myhome.bat app youtube           # 앱 프리셋 실행
  .\myhome.bat text "interstellar"   # 텍스트 입력
  .\myhome.bat screenshot screen.png # 화면 캡처 저장
  ```

### 2. 홈서버 Docker 배포

Docker Compose는 `./data:/app/data` 디렉터리를 볼륨으로 마운트하고 `DATA_DIR=/app/data`를 설정합니다. 최초 실행 시 `./data/config.json`이 없으면 `config.example.json`에서 자동으로 초기화되므로 별도 복사 없이 바로 실행할 수 있습니다.

```bash
export PC_MAC=AA-BB-CC-DD-EE-FF
docker compose up -d --build
docker compose ps
```

| 환경변수 | 기본값 | 자동 검색 | 설명 |
|---|---|---|---|
| `DATA_DIR` | *(미설정)* | - | `config.json`이 저장될 데이터 디렉터리 *(Docker 기본값: `/app/data`)* |
| `CONFIG_PATH` | *(미설정)* | - | 설정 파일 명시적 경로 *(설정 시 `DATA_DIR`보다 우선)* |
| `MYHOME_TOKEN` | `""` *(비활성)* | 미지원 | 웹 API(`/api/*`) 선택적 인증 토큰 *(설정 시 `Authorization: Bearer`, `X-MyHome-Token`, Basic 인증 요구)* |
| `SHIELD_HOST` / `SHIELD_PORT` | `192.168.1.10` / `5555` | 지원 (mDNS) | NVIDIA Shield TV IP 및 ADB 포트 *(웹 UI Shield 탭 탐색 가능)* |
| `KODI_HOST` / `KODI_PORT` | `""` (Shield IP 폴백) / `8080` | Shield IP 자동 사용 | Kodi HTTP JSON-RPC 주소 및 포트 *(비워두면 `SHIELD_HOST` 사용)* |
| `KODI_USER` / `KODI_PASSWORD` | `kodi` / `""` | 미지원 | Kodi HTTP 원격 제어 Basic Auth 계정 *(Kodi 설정 → 서비스 → 제어)* |
| `NEST_HOST` / `NEST_PORT` | `""` / `8009` | 지원 (mDNS) | Google Nest Hub IP 및 Cast 포트 *(웹 UI Nest 탭 탐색 가능)* |
| `PC_HOST` / `PC_PORT` / `PC_MAC` | `""` / `8766` / `""` | 지원 (LAN 스캔 + ARP) | Windows PC IP, 에이전트 포트, WoL MAC 주소 *(웹 UI PC 탭 탐색 가능)* |
| `PC_TOKEN` | `""` | 미지원 | PC 에이전트 인증 토큰 *(에이전트 창에서 복사해 웹 UI 또는 환경변수로 등록)* |

mDNS 기기 탐색, Nest TTS/알림판 역접속, Wake-on-LAN 브로드캐스트를 위해 `network_mode: host`를 사용합니다. 런타임 설정(`./data/config.json`)과 인증서(`.atv_certs/`, `.adb_keys/`)는 볼륨으로 유지됩니다. `data/`와 `config.json`에는 Kodi 비밀번호와 PC 토큰이 평문으로 저장되므로 Git에 커밋하지 마세요.

### 3. Windows PC 클라이언트 빌드 (`pc-agent`) *(선택 — Windows PC 제어 사용 시)*

Windows PC 제어를 사용하지 않으면 이 단계는 건너뛰어도 됩니다. PC 에이전트(`myhome-pc-agent.exe`)는 Rust로 작성되어 있으며, 빌드 후 생성되는 단일 `.exe` 파일(약 520KB)만 복사해 바로 실행할 수 있습니다.

**사전 설치 (Windows)**
1. [Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) 설치 시 **`C++를 사용한 데스크톱 개발`** 워크로드 선택
2. [Rustup](https://rustup.rs/) 설치 — `cargo`와 `rustc`(`x86_64-pc-windows-msvc`)가 함께 설치됩니다.
   ```powershell
   winget install Rustlang.Rustup
   # 설치 후 새 터미널에서 확인
   cargo --version
   ```

**빌드 및 실행 확인**
```powershell
cd pc-agent
cargo build --release

# 산출물: pc-agent\target\release\myhome-pc-agent.exe (약 520KB)
.\target\release\myhome-pc-agent.exe --help
.\target\release\myhome-pc-agent.exe status
```

빌드된 `myhome-pc-agent.exe`는 외부 런타임 의존성이 없으므로 원하는 폴더(예: `C:\Tools\myhome-pc-agent\`)에 복사한 뒤 실행하면 됩니다.

### 4. 기기별 최초 연결 *(사용할 기기만 설정)*

1. **NVIDIA Shield TV** *(선택)*
   - **기본 (Android TV Remote v2)**: 웹 UI **Shield** 탭에서 Remote v2 PIN 페어링(TV 화면 6자리 코드 입력)을 1회 마치면 리모컨 키 입력을 바로 사용할 수 있습니다.
   - *(선택 — ADB 고급 기능: 화면 캡처·텍스트 입력·앱 목록·셸)* Shield **설정 → 기기 환경설정 → 정보 → 빌드 7회 클릭** → **개발자 옵션 → 네트워크 디버깅 켜기** 후, ADB 최초 연결 시 TV 화면 팝업에서 **항상 허용**을 선택합니다.
2. **Google Nest Hub** *(선택)*
   - 웹 UI **Nest** 탭에서 **기기 탐색** 또는 IP(`:8009`) 직접 입력으로 연결합니다.
3. **Windows PC (`myhome-pc-agent`)** *(선택)*
   - 빌드한 `myhome-pc-agent.exe` 실행
   - *(선택 — 로그인 시 트레이 자동 실행)* `.\myhome-pc-agent.exe autostart on`
   - 관리자 권한 터미널에서 로컬 서브넷만 TCP `8766` 인바운드 허용:
     ```powershell
     netsh advfirewall firewall add rule name="myHome PC Agent" dir=in action=allow protocol=TCP localport=8766 remoteip=192.168.1.0/24 profile=private
     ```
   - 에이전트 창(또는 `myhome-pc-agent.exe config show`)에서 자동 발급된 토큰을 복사해 웹 UI **PC → 설정** 탭에 저장합니다.

---

## 프로젝트 구조

```text
myHome/
├── server/
│   ├── myhome.py              # 통합 웹 서버(:8765) 및 Shield ADB CLI
│   ├── kodi_client.py         # Kodi JSON-RPC HTTP API(:8080) 클라이언트
│   ├── shield_atv_remote.py   # Android TV Remote v2 비동기 클라이언트
│   ├── nest_cast.py           # Google Cast / DashCast / gTTS 컨트롤러
│   └── pc_control.py          # Wake-on-LAN 및 PC 에이전트 REST 클라이언트
├── web/index.html             # 통합 웹 리모컨 UI (Shield / Nest / PC)
├── pc-agent/                  # Windows용 Rust PC 에이전트 (~520KB)
├── kodi/addons/               # NVIDIA Shield TV용 Kodi 커스텀 애드온
│   ├── plugin.video.coupangm/ # CoupangPlay MINI
│   └── plugin.video.boritvm/  # BORITV MINI (M3U/EPG helper)
├── docs/                      # 상세 기술 문서
├── Dockerfile                 # 홈서버 컨테이너 이미지 정의
├── docker-compose.yml         # host 네트워크 배포 설정
└── myhome.bat                 # Windows 로컬 실행 래퍼
```

---

## 기술 문서

- [시스템 아키텍처](docs/architecture.md) — 전체 구성도, 기기별 통신 프로토콜, 디렉터리 구조, 보안 설계
- [API 레퍼런스](docs/api-reference.md) — 웹 서버(`/api/*`) 및 Rust PC 에이전트(`:8766`) HTTP REST 명세
- [Windows PC 에이전트 가이드](docs/pc-agent.md) — Rust 에이전트 빌드, CLI/GUI/트레이 사용법, 앱 프리셋·방화벽·WoL 설정
- [배포 및 운영 가이드](docs/deployment.md) — 로컬/Docker 배포, 환경변수 우선순위, NPM HTTPS 연동, 트러블슈팅

---

## License

[MIT](LICENSE)
