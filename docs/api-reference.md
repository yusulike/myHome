# myHome API 레퍼런스

myHome은 두 개의 HTTP REST API 계층을 제공합니다.
1. **myHome 통합 웹 서버 (`:8765`)** — 브라우저 UI 및 외부 호출용
2. **Windows PC 에이전트 (`:8766`)** — myHome 서버가 LAN 내부에서 호출하는 PC 로컬 제어용

모든 JSON 응답은 `Content-Type: application/json; charset=utf-8`을 사용합니다.

---

## 1. myHome 통합 웹 서버 (`:8765`)

### 1.1 NVIDIA Shield TV (`/api/*`, `/api/atv/*`)

| Method | Path | 설명 | 요청 Body (JSON) |
|---|---|---|---|
| `GET` | `/api/shield/discover` | mDNS(`_androidtvremote2._tcp.local.` / `_googlecast._tcp.local.`)로 LAN 내 Shield/Android TV 자동 탐색 | - |
| `GET` | `/api/status` | Shield ADB/Remote v2 연결 상태, 모델, 화면 상태, 실행 중 앱, 프리셋 목록 조회 | - |
| `POST` | `/api/connect` | Shield ADB 연결 및 설정 저장 (Remote v2 자동 연결 시도) | `{"host": "192.168.1.10", "port": 5555}` |
| `POST` | `/api/key` | 리모컨 키 입력 전송 (Remote v2 우선, 미연결 시 ADB 폴백) | `{"key": "home", "force_adb": false}` |
| `POST` | `/api/text` | 텍스트 입력 전송 (ADB `input text`) | `{"text": "interstellar"}` |
| `POST` | `/api/app` | 앱 실행 (프리셋 ID 또는 Android 패키지명) | `{"app": "youtube"}` |
| `GET` | `/api/apps` | 설치된 서드파티 앱 패키지 목록 조회 | - |
| `GET` | `/api/screenshot` | 현재 TV 화면 캡처 (`image/png` 바이너리 반환) | - |
| `POST` | `/api/atv/pair/start` | Android TV Remote v2 PIN 페어링 시작 | `{"host": "192.168.1.10"}` |
| `POST` | `/api/atv/pair/finish` | TV에 표시된 6자리 PIN 제출 | `{"code": "123456"}` |
| `POST` | `/api/atv/connect` | 기존 인증서로 Remote v2 재연결 | `{"host": "192.168.1.10"}` |

**지원 키 이름 (`key`)**:  
`up`, `down`, `left`, `right`, `ok`, `center`, `select`, `enter`, `back`, `home`, `menu`, `power`, `sleep`, `wake`, `volup`, `voldown`, `mute`, `play`, `pause`, `playpause`, `stop`, `next`, `prev`, `rewind`, `ff`, `search`, `del`, `backspace`, 또는 `KEYCODE_*` / 숫자 코드.

**내장 Shield 앱 프리셋 (`app`)**:  
`youtube`, `netflix`, `plex`, `disney`, `spotify`, `kodi`, `twitch`, `tving`, `wavve`, `coupang`, `prime`, `settings`.

---

### 1.2 Google Nest Hub (`/api/nest/*`)

| Method | Path | 설명 | 요청 Body (JSON) |
|---|---|---|---|
| `GET` | `/api/nest/discover` | mDNS로 LAN 내 Google Cast 기기 탐색 (약 4초) | - |
| `GET` | `/api/nest/status` | 연결된 Nest 기기 상태(볼륨, 음소거, 앱, 미디어) 조회 | - |
| `POST` | `/api/nest/connect` | Nest 기기 연결 및 설정 저장 | `{"host": "192.168.1.20", "port": 8009, "name": "Living Room Hub"}` |
| `POST` | `/api/nest/volume` | 절대 볼륨(`0~100`) 또는 상대 조절 | `{"level": 40}` 또는 `{"action": "up"\|"down"\|"mute"\|"unmute"\|"toggle"}` |
| `POST` | `/api/nest/media` | 현재 재생 미디어 제어 | `{"action": "play"\|"pause"\|"playpause"\|"stop"\|"quit"}` |
| `POST` | `/api/nest/tts` | 텍스트를 gTTS 음성(MP3)으로 방송 | `{"text": "안녕하세요", "lang": "ko"}` |
| `POST` | `/api/nest/board` | Nest 화면에 실시간 시계 포함 알림판 HTML 표시 | `{"title": "알림", "message": "내용", "theme": "dark"\|"warm"\|"accent"}` |
| `POST` | `/api/nest/web` | DashCast로 임의 웹페이지 전체 화면 표시 | `{"url": "https://...", "force": true, "reload_seconds": 0}` |
| `POST` | `/api/nest/play` | 외부 미디어 URL(이미지/영상/오디오) 캐스팅 | `{"url": "https://...", "title": "제목", "content_type": ""}` |
| `POST` | `/api/nest/upload` | Base64 로컬 파일 업로드 캐스팅 (최대 20MB) | `{"filename": "photo.jpg", "content_type": "image/jpeg", "data_base64": "..."}` |
| `POST` | `/api/nest/youtube` | YouTube URL 또는 11자리 영상 ID 재생 | `{"url": "https://youtu.be/..."}` |

**내부 스트리밍 엔드포인트 (Nest 기기 역접속용)**:
- `GET /api/nest/tts/<token>.mp3` (`audio/mpeg`)
- `GET /api/nest/board/<token>` (`text/html; charset=utf-8`)
- `GET /api/nest/media/<token>` (업로드 파일 MIME)

---

### 1.3 Windows PC (`/api/pc/*`)

| Method | Path | 설명 | 요청 Body (JSON) |
|---|---|---|---|
| `GET` | `/api/pc/discover` | LAN `/24` 서브넷에서 `myhome-pc-agent`(:8766) 탐색 및 ARP 테이블에서 MAC 주소 자동 추출 | - |
| `GET` | `/api/pc/status` | PC 온라인 상태, 호스트명, CPU/RAM, 가동시간, 볼륨, 앱 프리셋 조회 | - |
| `POST` | `/api/pc/config` | PC IP·포트·MAC·에이전트 토큰 설정 및 `config.json` 저장 | `{"host": "192.168.1.30", "port": 8766, "mac": "AA-BB-CC-DD-EE-FF", "token": "<TOKEN>"}` |
| `POST` | `/api/pc/wol` | 설정된 MAC 주소로 Wake-on-LAN 매직 패킷 전송 | `{}` |
| `POST` | `/api/pc/power` | 전원/화면 동작 실행 | `{"action": "lock"\|"monitor_off"\|"sleep"\|"shutdown"\|"reboot"\|"cancel_shutdown"}` |
| `POST` | `/api/pc/volume` | PC 마스터 볼륨 설정 또는 조절 | `{"level": 50}` 또는 `{"action": "up"\|"down"\|"mute"\|"unmute"\|"toggle_mute"}` |
| `POST` | `/api/pc/media` | Windows 전역 미디어 키 입력 | `{"action": "playpause"\|"next"\|"prev"\|"stop"}` |
| `POST` | `/api/pc/url` | PC 기본 브라우저에서 URL 열기 (`http://`, `https://`만 허용) | `{"url": "https://..."}` |
| `POST` | `/api/pc/app` | 에이전트에 등록된 앱 프리셋 실행 | `{"preset": "chrome"}` |
| `POST` | `/api/pc/clipboard` | 텍스트를 PC Windows 클립보드에 복사 | `{"text": "복사할 텍스트"}` |
| `POST` | `/api/pc/mouse` | Win32 `SendInput` 마우스 이동·클릭·더블클릭·휠 스크롤 | `{"action": "move"\|"click"\|"dblclick"\|"down"\|"up"\|"scroll", "dx": 10, "dy": -5, "button": "left"\|"right"\|"middle", "delta": 120}` |
| `POST` | `/api/pc/key` | 특수키 및 단축키 조합 전송 | `{"key": "enter"\|"ctrl+c"\|"alt+tab"\|"hangul", "modifiers": ["ctrl"]}` |
| `POST` | `/api/pc/text` | 유니코드 텍스트 직접 타이핑 (`KEYEVENTF_UNICODE`, 한글/영문 지원) | `{"text": "안녕하세요", "enter": true}` |

---

### 1.4 Kodi JSON-RPC (`/api/kodi/*`)

NVIDIA Shield TV에 설치된 Kodi의 HTTP JSON-RPC API(`:8080/jsonrpc`)를 프록시합니다. `KODI_HOST`가 비어 있으면 Shield TV의 `host`를 기본값으로 사용합니다.

| Method | Path | 설명 | 요청 Body (JSON) |
|---|---|---|---|
| `GET` | `/api/kodi/status` | Kodi 연결 상태, 버전, 볼륨/음소거, 재생 중 미디어 정보, 재생 시간·진행률, 자막·오디오 트랙 목록 조회 | - |
| `GET` | `/api/kodi/channels` | Kodi PVR Live TV 채널 목록 및 현재 방영 프로그램 조회 (PVR 미설정 시 빈 배열 `[]` 반환) | - |
| `GET` | `/api/kodi/thumb?path=...` | Kodi `image://` 썸네일/팬아트 이미지 프록시 (`Cache-Control: max-age=300`) | - |
| `POST` | `/api/kodi/config` | Kodi 호스트·포트·계정 설정 저장(`config.json`) 및 상태 반환 | `{"host": "", "port": 8080, "user": "kodi", "password": ""}` |
| `POST` | `/api/kodi/player` | 재생 제어 (`playpause`, `stop`, `next`, `prev`, `seek`) | `{"action": "playpause"}` 또는 `{"action": "seek", "percentage": 42.5}` / `{"action": "seek", "step": "smallforward"}` / `{"action": "seek", "seconds": 120}` |
| `POST` | `/api/kodi/volume` | Kodi 볼륨 설정(`0~100`) 또는 상대 조절/음소거 토글 | `{"level": 80}` 또는 `{"action": "up"\|"down"\|"mute"}` |
| `POST` | `/api/kodi/text` | Kodi 입력창에 UTF-8 텍스트(한글 포함) 직접 전송 (`Input.SendText`) | `{"text": "인터스텔라", "done": true}` |
| `POST` | `/api/kodi/subtitle` | 자막 켜기/끄기 또는 트랙 전환 (`Player.SetSubtitle`) | `{"enable": true}` 또는 `{"index": 0}` 또는 `{"action": "on"\|"off"\|"next"\|"previous"}` |
| `POST` | `/api/kodi/audio` | 오디오 트랙 선택 또는 전환 (`Player.SetAudioStream`) | `{"index": 0}` 또는 `{"action": "next"\|"previous"}` |
| `POST` | `/api/kodi/notify` | TV 화면 우상단에 Kodi OSD 알림 토스트 표시 (`GUI.ShowNotification`) | `{"title": "myHome", "message": "택배 도착", "displaytime": 5000, "image": "info"\|"warning"\|"error"}` |
| `POST` | `/api/kodi/open` | 스트림 URL, PVR 채널, 애드온, 비디오 창 경로 바로 열기 | `{"url": "https://..."}` / `{"addon_id": "plugin.video.coupangm"}` / `{"channel_id": 1}` / `{"window_path": "plugin://..."}` |

---

## 2. Rust PC 에이전트 로컬 API (`:8766`)

`/api/health`를 제외한 모든 요청에는 아래 인증 헤더 중 하나가 필요합니다.
- `Authorization: Bearer <PC_AGENT_TOKEN>`
- `X-Agent-Token: <PC_AGENT_TOKEN>`

인증 실패 시 HTTP `401 Unauthorized`와 `{"ok": false, "error": "인증 토큰이 올바르지 않습니다."}`를 반환합니다.

| Method | Path | 인증 | 설명 |
|---|---|---|---|
| `GET` | `/api/health` | 불필요 | 서비스 생존 여부 및 버전 확인 (`{"ok": true, "service": "myhome-pc-agent", "version": "0.1.0"}`) |
| `GET` | `/api/status` | 필수 | 호스트명, OS, LAN IP, CPU%, RAM 사용량(GB/%), Uptime(초), 볼륨/음소거, 프리셋 목록 반환 |
| `POST` | `/api/power` | 필수 | `{"action": "lock" \| "monitor_off" \| "sleep" \| "shutdown" \| "reboot" \| "cancel_shutdown"}` |
| `POST` | `/api/volume` | 필수 | `{"level": 0..100}` 또는 `{"action": "up" \| "down" \| "mute" \| "unmute" \| "toggle_mute"}` |
| `POST` | `/api/media` | 필수 | `{"action": "playpause" \| "next" \| "prev" \| "stop"}` |
| `POST` | `/api/util/url` | 필수 | `{"url": "https://..."}` |
| `POST` | `/api/util/app` | 필수 | `{"preset": "chrome" \| "explorer" \| "notepad" \| "terminal" \| "calc" \| "vscode"}` |
| `POST` | `/api/util/clipboard` | 필수 | `{"text": "..."}` |
| `POST` | `/api/input/mouse` | 필수 | `{"action": "move" \| "click" \| "dblclick" \| "down" \| "up" \| "scroll", "dx": 0, "dy": 0, "button": "left", "delta": 0}` |
| `POST` | `/api/input/key` | 필수 | `{"key": "enter" \| "ctrl+c" \| "alt+tab", "modifiers": []}` |
| `POST` | `/api/input/text` | 필수 | `{"text": "...", "enter": false}` (최대 4096자) |

### 응답 예시 (`GET /api/status`)

```json
{
  "ok": true,
  "online": true,
  "hostname": "MY-WINDOWS-PC",
  "os": "Windows 11 Pro",
  "lan_ip": "192.168.1.30",
  "cpu_percent": 4.2,
  "ram_used_gb": 11.4,
  "ram_total_gb": 32.0,
  "ram_percent": 35.6,
  "uptime_seconds": 14520,
  "volume": 48,
  "muted": false,
  "presets": [
    { "id": "calc", "label": "계산기" },
    { "id": "chrome", "label": "Chrome" },
    { "id": "explorer", "label": "탐색기" },
    { "id": "notepad", "label": "메모장" },
    { "id": "terminal", "label": "터미널" },
    { "id": "vscode", "label": "VS Code" }
  ]
}
```
