# 배포 및 운영 가이드

myHome은 **로컬 Windows 실행**과 **홈서버 Docker 배포** 두 가지 방식을 모두 지원합니다.

---

## 1. 로컬 실행 (Windows / Python)

### 사전 요구사항
- Python 3.11+
- Android SDK Platform-Tools (`adb`가 `PATH`에 있거나 `ADB_PATH` 환경변수로 지정)

### 설치 및 실행

```powershell
pip install -r requirements.txt

# 웹 리모컨 서버 실행 (기본 0.0.0.0:8765)
.\myhome.bat web

# Shield ADB CLI 예시
.\myhome.bat connect
.\myhome.bat status
.\myhome.bat key home
.\myhome.bat app youtube
```

- 접속 주소: `http://127.0.0.1:8765` (같은 LAN의 모바일: `http://<PC_LAN_IP>:8765`)

---

## 2. 홈서버 Docker 배포

### 2.1 `docker-compose.yml` 구성

`./data:/app/data` 디렉터리 볼륨 마운트와 `DATA_DIR=/app/data`를 사용합니다. 최초 실행 시 `./data/config.json`이 없으면 컨테이너 내부의 `config.example.json`에서 자동으로 초기화되므로 별도로 파일을 미리 만들지 않아도 됩니다. `data/`와 `config.json`은 Git 추적에서 제외되며, Kodi 비밀번호와 PC 토큰이 평문으로 저장되니 커밋하지 마세요.

```yaml
services:
  myhome-remote:
    build: .
    container_name: myhome-remote
    restart: unless-stopped
    # mDNS(Google Cast 탐색), Shield ADB/Remote v2, Nest TTS 콜백, WoL 브로드캐스트를 위해 host 네트워크 사용
    network_mode: host
    environment:
      - TZ=Asia/Seoul
      - DATA_DIR=/app/data
      - MYHOME_TOKEN=${MYHOME_TOKEN:-}
      - SHIELD_HOST=${SHIELD_HOST:-}
      - SHIELD_PORT=${SHIELD_PORT:-}
      - KODI_HOST=${KODI_HOST:-}
      - KODI_PORT=${KODI_PORT:-}
      - KODI_USER=${KODI_USER:-}
      - KODI_PASSWORD=${KODI_PASSWORD:-}
      - NEST_HOST=${NEST_HOST:-}
      - NEST_PORT=${NEST_PORT:-}
      - PC_HOST=${PC_HOST:-}
      - PC_PORT=${PC_PORT:-}
      - PC_MAC=${PC_MAC:-}
      - PC_TOKEN=${PC_TOKEN:-}
    volumes:
      - ./data:/app/data
      - ./.atv_certs:/app/.atv_certs
      - ./.adb_keys:/root/.android
```

### 2.2 환경변수 우선순위

설정 파일 경로는 `CONFIG_PATH` > `<DATA_DIR>/config.json` > `./data/config.json`(존재 시) > `./config.json` 순으로 결정되며, 서버 시작 시 `환경변수 > config.json > 코드 기본값` 순으로 값이 적용됩니다.

| 환경변수 | 기본값 | 자동 검색 | 설명 |
|---|---|---|---|
| `CONFIG_PATH` | *(미설정)* | - | 설정 파일 명시적 경로 *(설정 시 `DATA_DIR`보다 우선)* |
| `DATA_DIR` | *(미설정)* | - | `config.json`이 저장될 데이터 디렉터리 *(Docker 기본값: `/app/data`)* |
| `MYHOME_TOKEN` | `""` *(비활성)* | 미지원 | 웹 API(`/api/*`) 선택적 인증 토큰 *(설정 시 `Authorization: Bearer`, `X-MyHome-Token`, Basic 인증 요구; 정적 UI 및 Nest TTS/알림판/미디어 콜백은 예외)* |
| `SHIELD_HOST` / `SHIELD_PORT` | `192.168.1.10` / `5555` | 지원 (mDNS) | NVIDIA Shield TV IP 및 ADB 포트 *(웹 UI Shield 탭 탐색 가능)* |
| `KODI_HOST` / `KODI_PORT` | `""` (Shield IP 폴백) / `8080` | Shield IP 자동 사용 | Kodi HTTP JSON-RPC 주소 및 포트 *(비워두면 `SHIELD_HOST` 사용)* |
| `KODI_USER` / `KODI_PASSWORD` | `kodi` / `""` | 미지원 | Kodi HTTP 원격 제어 Basic Auth 계정 *(Kodi 설정 → 서비스 → 제어)* |
| `NEST_HOST` / `NEST_PORT` / `NEST_NAME` | `""` / `8009` / `""` | 지원 (mDNS) | Google Nest Hub 주소 및 이름 *(웹 UI Nest 탭 탐색 가능)* |
| `PC_HOST` / `PC_PORT` / `PC_MAC` | `""` / `8766` / `""` | 지원 (LAN 스캔 + ARP) | Windows PC IP, 에이전트 포트, WoL MAC 주소 *(웹 UI PC 탭 탐색 가능)* |
| `PC_TOKEN` | `""` | 미지원 | PC 에이전트 인증 토큰 *(에이전트에서 복사해 웹 UI 또는 환경변수로 등록)* |
| `ADB_PATH` | 자동 탐색 | 자동 탐색 | 커스텀 `adb` 바이너리 경로 |

### 2.3 배포 및 재빌드 절차

```bash
# 홈서버(/path/to/myhome)에서 실행
docker compose up -d --build

# 컨테이너 상태 및 로그 확인
docker compose ps
docker logs --tail 30 myhome-remote

# 로컬 헬스체크
curl -s http://127.0.0.1:8765/api/pc/status
```

> **주의**: 컨테이너 볼륨으로 마운트되는 `data/`(`data/config.json`), `.atv_certs/`, `.adb_keys/`는 배포 시 덮어쓰지 않도록 유지합니다. 기존 단일 파일 마운트(`./config.json`)에서 마이그레이션할 경우 `mkdir -p data && mv config.json data/config.json`으로 옮긴 뒤 재기동하면 됩니다.

---

## 3. Nginx Proxy Manager (NPM) HTTPS 연동

외부/모바일에서 HTTPS로 안전하게 접속하려면 홈서버의 NPM에서 리버스 프록시를 설정합니다.

- **Domain Names**: `myhome.example.com`
- **Scheme**: `http`
- **Forward Hostname / IP**: `<HOMESERVER_IP>`
- **Forward Port**: `8765`
- **SSL**: Let's Encrypt 개별 인증서 발급 + **Force SSL: ON**
- **접근 제어(권장)**: NPM Access List 또는 사설 VPN/LAN 제한 적용

---

## 4. 최초 기기 연결 체크리스트

1. **NVIDIA Shield TV** *(선택)*
   - **기본 (Android TV Remote v2)**: 웹 UI에서 Remote v2 PIN 페어링(6자리 코드 입력) 수행 → `.atv_certs/`에 인증서 저장
   - *(선택 — ADB 고급 기능: 화면 캡처·텍스트·앱 목록·셸)* Shield 설정 → 기기 환경설정 → 정보 → **빌드 7회 클릭** → 개발자 옵션 → **네트워크 디버깅 켜기** → ADB 최초 연결 시 TV 화면 팝업에서 **항상 허용** 선택
2. **Google Nest Hub**
   - 웹 UI **Nest** 탭에서 **기기 탐색** 또는 IP(`192.168.1.20:8009`) 직접 연결
3. **Windows PC**
   - Windows 방화벽 TCP `8766` 로컬 서브넷 허용 ([PC 에이전트 문서](./pc-agent.md) 참고)
   - `myhome-pc-agent.exe` 실행 후 트레이/창에서 토큰 복사
   - 웹 UI **PC → 설정** 탭에서 토큰 저장

---

## 5. 트러블슈팅

| 증상 | 원인 | 해결 방법 |
|---|---|---|
| `Unexpected token '<', "<!DOCTYPE "...` | 구버전 서버(`127.0.0.1:8765`)와 새 서버(`0.0.0.0:8765`) 중복 실행 | 기존 프로세스 종료 후 단일 서버만 실행 |
| Nest TTS/알림판 재생 실패 | 웹 서버가 `127.0.0.1`에만 바인드되어 Nest가 역접속 불가 | `--bind 0.0.0.0` 또는 Docker `network_mode: host` 사용 |
| Docker 빌드 후 `ModuleNotFoundError` | `Dockerfile`의 `COPY` 목록에 신규 `.py` 모듈 누락 | `Dockerfile`에 모듈 파일 추가 후 `--build` 재기동 |
| PC 상태가 `online: false` | 에이전트 미실행, 토큰 불일치, 또는 Windows 방화벽 차단 | 에이전트 실행 확인, `netsh` 방화벽 규칙 추가, 토큰 재등록 |
| Nest Hub 액정이 완전히 꺼지지 않음 | Google Cast 프로토콜(8009)은 물리 백라이트 OFF 미지원 | 음성 명령(*"헤이 구글, 화면 꺼줘"*) 또는 주변광 센서 설정 사용 |
