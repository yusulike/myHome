# Windows PC 에이전트 (`myhome-pc-agent`)

`myhome-pc-agent`는 myHome 웹 리모컨에서 Windows PC를 원격 제어하기 위해 Rust로 작성된 **초경량 단일 바이너리(약 520KB)** 에이전트입니다.

---

## 1. 주요 특징

- **단일 네이티브 바이너리**: 외부 런타임(Python, Node.js, .NET, WebView2) 없이 순수 Win32 API로 동작합니다.
- **GUI + 시스템 트레이 + CLI 통합**: `#![windows_subsystem = "windows"]`와 `AttachConsole`을 조합해 GUI 실행 시 콘솔 창이 뜨지 않으며, 터미널에서 CLI 명령 실행 시 정상 출력됩니다.
- **Windows 네이티브 제어**:
  - **오디오**: Windows Core Audio (`IAudioEndpointVolume`) 마스터 볼륨/음소거 제어
  - **미디어 키**: `SendInput`으로 `VK_MEDIA_PLAY_PAUSE`, `NEXT`, `PREV`, `STOP` 전송
  - **마우스 · 키보드 에뮬레이션**: Win32 `SendInput`으로 마우스 상대 이동(`MOUSEEVENTF_MOVE`)·클릭·더블클릭·휠 스크롤, 특수키·단축키(`ctrl+c`, `alt+tab`, `win+d`, `hangul` 등), 유니코드 텍스트 입력(`KEYEVENTF_UNICODE`) 지원 *(UIPI 제약으로 일반 권한 실행 시 관리자 권한 창에는 입력이 차단됩니다)*
  - **전원/화면**: `LockWorkStation`, `WM_SYSCOMMAND (SC_MONITORPOWER)`, `SetSuspendState`, `shutdown /s /t 3`, `/r /t 3`, `/a`
  - **유틸리티**: `ShellExecuteW`로 URL/앱 프리셋 실행, `CF_UNICODETEXT` 유니코드 클립보드 쓰기
  - **시스템 모니터링**: `sysinfo` 기반 CPU/RAM/Uptime/OS/호스트명 수집

---

## 2. 빌드 방법 *(선택 — Windows PC 제어 사용 시)*

### 2.1 사전 요구사항 (Windows)
1. [Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) (`C++를 사용한 데스크톱 개발` 워크로드)
2. [Rustup](https://rustup.rs/) — 설치 시 `cargo`와 `rustc`(`x86_64-pc-windows-msvc` 툴체인)가 함께 설치됩니다.

```powershell
# winget으로 Rustup(cargo 포함) 설치 예시
winget install Rustlang.Rustup

# 설치 후 새 터미널에서 cargo 확인
cargo --version
```

### 2.2 릴리스 빌드 및 확인

```powershell
cd pc-agent
cargo build --release
```

- **산출물**: `pc-agent\target\release\myhome-pc-agent.exe` (약 520KB)
- **최적화 프로파일** (`Cargo.toml`): `opt-level = "z"`, `lto = true`, `codegen-units = 1`, `strip = true`, `panic = "abort"`
- **동작 확인**:
  ```powershell
  .\target\release\myhome-pc-agent.exe --help
  .\target\release\myhome-pc-agent.exe status
  ```

### 2.3 단일 파일 설치 (복사)
외부 DLL이나 런타임이 필요 없으므로 `myhome-pc-agent.exe`만 원하는 경로(예: `C:\Tools\myhome-pc-agent\`)로 복사해 실행하면 됩니다. 복사 후 해당 위치에서 `.\myhome-pc-agent.exe autostart on`을 실행하면 복사된 경로 기준으로 로그인 자동 실행이 등록됩니다.

---

## 3. 실행 모드 및 CLI 명령

```powershell
# 1) GUI 상태 창 + 시스템 트레이 + HTTP 서버(:8766) 실행
.\myhome-pc-agent.exe

# 2) 시스템 트레이로 숨긴 상태로 시작 (로그인 자동 실행용)
.\myhome-pc-agent.exe --minimized

# 3) 창/트레이 없이 HTTP 서버만 실행
.\myhome-pc-agent.exe --headless

# 4) 현재 PC 상태 JSON 조회
.\myhome-pc-agent.exe status

# 5) 설정 파일 경로 및 현재 설정(토큰 포함) 확인
.\myhome-pc-agent.exe config show

# 6) 인증 토큰 재발급
.\myhome-pc-agent.exe config rotate-token

# 7) Windows 로그인 시 자동 실행 등록/해제/확인
.\myhome-pc-agent.exe autostart on
.\myhome-pc-agent.exe autostart off
.\myhome-pc-agent.exe autostart status

# 8) 로컬 동작 직접 실행 (테스트/스크립트용)
.\myhome-pc-agent.exe exec lock
.\myhome-pc-agent.exe exec monitor-off
.\myhome-pc-agent.exe exec volume 50
.\myhome-pc-agent.exe exec volume toggle
.\myhome-pc-agent.exe exec media playpause
.\myhome-pc-agent.exe exec open-url https://example.com
.\myhome-pc-agent.exe exec launch chrome
.\myhome-pc-agent.exe exec clipboard "hello"
```

---

## 4. 설정 파일 (`agent_config.json`)

최초 실행 시 `%APPDATA%\myhome-pc-agent\agent_config.json`에 자동 생성됩니다.

```json
{
  "bind": "0.0.0.0",
  "port": 8766,
  "token": "<48자리-랜덤-HEX-토큰>",
  "presets": {
    "chrome":   { "label": "Chrome",  "path": "chrome",       "args": [] },
    "explorer": { "label": "탐색기",  "path": "explorer.exe", "args": [] },
    "notepad":  { "label": "메모장",  "path": "notepad.exe",  "args": [] },
    "terminal": { "label": "터미널",  "path": "wt.exe",       "args": [] },
    "calc":     { "label": "계산기",  "path": "calc.exe",     "args": [] },
    "vscode":   { "label": "VS Code", "path": "code",         "args": [] }
  }
}
```

- `presets`에 원하는 항목을 추가한 뒤 에이전트를 재시작하면 웹 UI의 **PC → 유틸리티** 탭에 자동으로 반영됩니다.
- `token`은 민감 정보이므로 Git 저장소에 커밋하지 마세요.

---

## 5. Windows 방화벽 및 Wake-on-LAN 설정

### 5.1 방화벽 인바운드 허용 (로컬 서브넷 한정)

관리자 권한 PowerShell/CMD에서 아래 명령을 실행해 같은 LAN(`192.168.1.0/24`)에서만 포트 `8766` 접속을 허용합니다.

```powershell
netsh advfirewall firewall add rule name="myHome PC Agent" dir=in action=allow protocol=TCP localport=8766 remoteip=192.168.1.0/24 profile=private
```

규칙 확인 및 삭제:
```powershell
netsh advfirewall firewall show rule name="myHome PC Agent"
netsh advfirewall firewall delete rule name="myHome PC Agent"
```

### 5.2 Wake-on-LAN (전원 켜기) 사전 조건

1. **메인보드 BIOS/UEFI**: `Power On By PCI-E` / `Wake on LAN` 활성화, `ErP Ready` 비활성화
2. **Windows 장치 관리자 → 네트워크 어댑터 속성**:
   - **고급**: `Wake on Magic Packet` = `Enabled`
   - **전원 관리**: `이 장치를 사용하여 컴퓨터의 대기 모드를 종료할 수 있음` 및 `매직 패킷만 컴퓨터의 대기 모드를 종료할 수 있음` 체크
3. **Windows 제어판 → 전원 옵션**: 빠른 시작 켜기(Fast Startup) 해제 권장
