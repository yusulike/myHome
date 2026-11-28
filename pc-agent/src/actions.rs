use crate::config::AgentConfig;
use serde::Serialize;
use std::ffi::OsStr;
use std::net::UdpSocket;
use std::os::windows::ffi::OsStrExt;
use std::os::windows::process::CommandExt;
use std::process::Command;
use std::sync::Mutex;
use std::thread;
use std::time::Duration;
use sysinfo::System;
use windows::core::PCWSTR;
use windows::Win32::Foundation::{HANDLE, HWND, LPARAM, WPARAM};
use windows::Win32::Media::Audio::Endpoints::IAudioEndpointVolume;
use windows::Win32::Media::Audio::{eConsole, eRender, IMMDeviceEnumerator, MMDeviceEnumerator};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CLSCTX_ALL, COINIT_MULTITHREADED,
};
use windows::Win32::System::DataExchange::{
    CloseClipboard, EmptyClipboard, OpenClipboard, SetClipboardData,
};
use windows::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE};
use windows::Win32::System::Power::SetSuspendState;
use windows::Win32::System::Shutdown::LockWorkStation;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT, KEYBD_EVENT_FLAGS,
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_HWHEEL,
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP,
    MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL,
    MOUSE_EVENT_FLAGS, MOUSEINPUT, VIRTUAL_KEY, VK_BACK, VK_BROWSER_BACK, VK_BROWSER_FORWARD,
    VK_BROWSER_REFRESH, VK_CAPITAL, VK_CONTROL, VK_DELETE, VK_DOWN, VK_END, VK_ESCAPE, VK_F1,
    VK_F10, VK_F11, VK_F12, VK_F2, VK_F3, VK_F4, VK_F5, VK_F6, VK_F7, VK_F8, VK_F9, VK_HANGUL,
    VK_HANJA, VK_HOME, VK_INSERT, VK_LEFT, VK_LWIN, VK_MEDIA_NEXT_TRACK, VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV_TRACK, VK_MEDIA_STOP, VK_MENU, VK_NEXT, VK_OEM_1, VK_OEM_2, VK_OEM_3, VK_OEM_4,
    VK_OEM_5, VK_OEM_6, VK_OEM_7, VK_OEM_COMMA, VK_OEM_MINUS, VK_OEM_PERIOD, VK_OEM_PLUS,
    VK_PRIOR, VK_RETURN, VK_RIGHT, VK_SHIFT, VK_SNAPSHOT, VK_SPACE, VK_TAB, VK_UP, VK_VOLUME_DOWN,
    VK_VOLUME_MUTE, VK_VOLUME_UP,
};
use windows::Win32::UI::Shell::ShellExecuteW;
use windows::Win32::UI::WindowsAndMessaging::{
    PostMessageW, HWND_BROADCAST, SC_MONITORPOWER, SW_SHOWNORMAL, WM_SYSCOMMAND,
};

const CF_UNICODETEXT: u32 = 13;
const CREATE_NO_WINDOW: u32 = 0x08000000;

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

pub struct SystemMonitor {
    sys: Mutex<System>,
}

#[derive(Debug, Clone, Serialize)]
pub struct PresetSummary {
    pub id: String,
    pub label: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct PcStatus {
    pub ok: bool,
    pub online: bool,
    pub hostname: String,
    pub os: String,
    pub lan_ip: String,
    pub cpu_percent: f32,
    pub ram_used_gb: f64,
    pub ram_total_gb: f64,
    pub ram_percent: f32,
    pub uptime_seconds: u64,
    pub volume: Option<u8>,
    pub muted: Option<bool>,
    pub presets: Vec<PresetSummary>,
}

impl SystemMonitor {
    pub fn new() -> Self {
        let mut sys = System::new_all();
        sys.refresh_cpu_usage();
        sys.refresh_memory();
        Self {
            sys: Mutex::new(sys),
        }
    }

    pub fn snapshot(&self, cfg: &AgentConfig) -> PcStatus {
        let (cpu_percent, ram_used_gb, ram_total_gb, ram_percent) = {
            let mut sys = self.sys.lock().unwrap();
            sys.refresh_cpu_usage();
            sys.refresh_memory();
            let cpu = (sys.global_cpu_usage() * 10.0).round() / 10.0;
            let used = sys.used_memory() as f64;
            let total = sys.total_memory().max(1) as f64;
            let used_gb = ((used / 1_073_741_824.0) * 10.0).round() / 10.0;
            let total_gb = ((total / 1_073_741_824.0) * 10.0).round() / 10.0;
            let pct = (((used / total) * 1000.0).round() / 10.0) as f32;
            (cpu, used_gb, total_gb, pct)
        };

        let (volume, muted) = match get_audio_state() {
            Ok((v, m)) => (Some(v), Some(m)),
            Err(_) => (None, None),
        };

        let presets = cfg
            .presets
            .iter()
            .map(|(id, p)| PresetSummary {
                id: id.clone(),
                label: p.label.clone(),
            })
            .collect();

        PcStatus {
            ok: true,
            online: true,
            hostname: System::host_name().unwrap_or_else(|| "Windows-PC".into()),
            os: System::long_os_version().unwrap_or_else(|| "Windows".into()),
            lan_ip: get_lan_ip(),
            cpu_percent,
            ram_used_gb,
            ram_total_gb,
            ram_percent,
            uptime_seconds: System::uptime(),
            volume,
            muted,
            presets,
        }
    }
}

pub fn get_lan_ip() -> String {
    if let Ok(sock) = UdpSocket::bind("0.0.0.0:0") {
        if sock.connect("192.168.0.1:80").is_ok() || sock.connect("8.8.8.8:80").is_ok() {
            if let Ok(addr) = sock.local_addr() {
                return addr.ip().to_string();
            }
        }
    }
    "127.0.0.1".into()
}

fn with_endpoint_volume<T, F: FnOnce(&IAudioEndpointVolume) -> Result<T, String>>(
    f: F,
) -> Result<T, String> {
    unsafe {
        let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
        let enumerator: IMMDeviceEnumerator =
            CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)
                .map_err(|e| format!("오디오 장치 열거자 초기화 실패: {e}"))?;
        let device = enumerator
            .GetDefaultAudioEndpoint(eRender, eConsole)
            .map_err(|e| format!("기본 출력 오디오 장치를 찾을 수 없음: {e}"))?;
        let endpoint: IAudioEndpointVolume = device
            .Activate(CLSCTX_ALL, None)
            .map_err(|e| format!("오디오 볼륨 인터페이스 활성화 실패: {e}"))?;
        f(&endpoint)
    }
}

pub fn get_audio_state() -> Result<(u8, bool), String> {
    with_endpoint_volume(|ep| unsafe {
        let scalar = ep
            .GetMasterVolumeLevelScalar()
            .map_err(|e| format!("볼륨 조회 실패: {e}"))?;
        let muted = ep
            .GetMute()
            .map_err(|e| format!("음소거 상태 조회 실패: {e}"))?
            .as_bool();
        let pct = (scalar * 100.0).round().clamp(0.0, 100.0) as u8;
        Ok((pct, muted))
    })
}

pub fn set_volume(level: u8) -> Result<(u8, bool), String> {
    let clamped = level.min(100);
    with_endpoint_volume(|ep| unsafe {
        ep.SetMasterVolumeLevelScalar(clamped as f32 / 100.0, std::ptr::null())
            .map_err(|e| format!("볼륨 설정 실패: {e}"))?;
        let muted = ep.GetMute().map(|b| b.as_bool()).unwrap_or(false);
        Ok((clamped, muted))
    })
}

pub fn adjust_volume(action: &str) -> Result<(u8, bool), String> {
    let act = action.trim().to_lowercase();
    with_endpoint_volume(|ep| unsafe {
        let cur = ep
            .GetMasterVolumeLevelScalar()
            .map_err(|e| format!("볼륨 조회 실패: {e}"))?;
        let cur_mute = ep
            .GetMute()
            .map_err(|e| format!("음소거 조회 실패: {e}"))?
            .as_bool();

        match act.as_str() {
            "up" => {
                let next = (cur + 0.05).clamp(0.0, 1.0);
                ep.SetMasterVolumeLevelScalar(next, std::ptr::null())
                    .map_err(|e| format!("볼륨 증가 실패: {e}"))?;
                if cur_mute {
                    let _ = ep.SetMute(false, std::ptr::null());
                }
            }
            "down" => {
                let next = (cur - 0.05).clamp(0.0, 1.0);
                ep.SetMasterVolumeLevelScalar(next, std::ptr::null())
                    .map_err(|e| format!("볼륨 감소 실패: {e}"))?;
            }
            "mute" => {
                ep.SetMute(true, std::ptr::null())
                    .map_err(|e| format!("음소거 실패: {e}"))?;
            }
            "unmute" => {
                ep.SetMute(false, std::ptr::null())
                    .map_err(|e| format!("음소거 해제 실패: {e}"))?;
            }
            "toggle_mute" | "toggle" => {
                ep.SetMute(!cur_mute, std::ptr::null())
                    .map_err(|e| format!("음소거 토글 실패: {e}"))?;
            }
            _ => return Err(format!("지원하지 않는 볼륨 동작: {action}")),
        }

        let scalar = ep.GetMasterVolumeLevelScalar().unwrap_or(cur);
        let muted = ep.GetMute().map(|b| b.as_bool()).unwrap_or(cur_mute);
        Ok(((scalar * 100.0).round().clamp(0.0, 100.0) as u8, muted))
    })
}

fn send_vk(vk: VIRTUAL_KEY) -> Result<(), String> {
    unsafe {
        let inputs = [
            INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: vk,
                        ..Default::default()
                    },
                },
            },
            INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: vk,
                        dwFlags: KEYEVENTF_KEYUP,
                        ..Default::default()
                    },
                },
            },
        ];
        let sent = SendInput(&inputs, std::mem::size_of::<INPUT>() as i32);
        if sent == 0 {
            return Err("미디어 키 입력 전송에 실패했습니다.".into());
        }
        Ok(())
    }
}

pub fn media_action(action: &str) -> Result<String, String> {
    let act = action.trim().to_lowercase();
    let vk = match act.as_str() {
        "playpause" | "play" | "pause" => VK_MEDIA_PLAY_PAUSE,
        "next" => VK_MEDIA_NEXT_TRACK,
        "prev" | "previous" => VK_MEDIA_PREV_TRACK,
        "stop" => VK_MEDIA_STOP,
        _ => return Err(format!("지원하지 않는 미디어 동작: {action}")),
    };
    send_vk(vk)?;
    Ok(act)
}

pub fn power_action(action: &str) -> Result<String, String> {
    let act = action.trim().to_lowercase();
    match act.as_str() {
        "lock" => {
            unsafe { LockWorkStation() }.map_err(|e| format!("화면 잠금 실패: {e}"))?;
            Ok("화면을 잠갔습니다.".into())
        }
        "monitor_off" | "monitor-off" => {
            thread::spawn(|| {
                thread::sleep(Duration::from_millis(250));
                unsafe {
                    let _ = PostMessageW(
                        HWND_BROADCAST,
                        WM_SYSCOMMAND,
                        WPARAM(SC_MONITORPOWER as usize),
                        LPARAM(2),
                    );
                }
            });
            Ok("모니터 전원을 끕니다.".into())
        }
        "sleep" => {
            thread::spawn(|| {
                thread::sleep(Duration::from_millis(400));
                unsafe {
                    let _ = SetSuspendState(false, false, false);
                }
            });
            Ok("PC를 절전 모드로 전환합니다.".into())
        }
        "shutdown" => {
            let status = Command::new("shutdown")
                .args(["/s", "/t", "3"])
                .creation_flags(CREATE_NO_WINDOW)
                .status()
                .map_err(|e| format!("종료 명령 실행 실패: {e}"))?;
            if !status.success() {
                return Err("종료 명령이 실패했습니다.".into());
            }
            Ok("3초 후 PC를 종료합니다.".into())
        }
        "reboot" | "restart" => {
            let status = Command::new("shutdown")
                .args(["/r", "/t", "3"])
                .creation_flags(CREATE_NO_WINDOW)
                .status()
                .map_err(|e| format!("재부팅 명령 실행 실패: {e}"))?;
            if !status.success() {
                return Err("재부팅 명령이 실패했습니다.".into());
            }
            Ok("3초 후 PC를 재부팅합니다.".into())
        }
        "cancel_shutdown" | "abort" => {
            let _ = Command::new("shutdown")
                .args(["/a"])
                .creation_flags(CREATE_NO_WINDOW)
                .status();
            Ok("예약된 종료/재부팅을 취소했습니다.".into())
        }
        _ => Err(format!("지원하지 않는 전원 동작: {action}")),
    }
}

pub fn open_url(url: &str) -> Result<String, String> {
    let trimmed = url.trim();
    if !(trimmed.starts_with("http://") || trimmed.starts_with("https://")) {
        return Err("http:// 또는 https:// URL만 열 수 있습니다.".into());
    }
    shell_open(trimmed, None)?;
    Ok(trimmed.to_string())
}

pub fn launch_preset(cfg: &AgentConfig, preset_id: &str) -> Result<String, String> {
    let key = preset_id.trim().to_lowercase();
    let preset = cfg
        .presets
        .get(&key)
        .ok_or_else(|| format!("등록되지 않은 프리셋입니다: {preset_id}"))?;
    let args_str = if preset.args.is_empty() {
        None
    } else {
        Some(preset.args.join(" "))
    };
    shell_open(&preset.path, args_str.as_deref())?;
    Ok(preset.label.clone())
}

pub fn shell_open(target: &str, params: Option<&str>) -> Result<(), String> {
    unsafe {
        let op = to_wide("open");
        let file = to_wide(target);
        let par_wide = params.map(to_wide);
        let par_ptr = par_wide
            .as_ref()
            .map(|v| PCWSTR(v.as_ptr()))
            .unwrap_or(PCWSTR::null());
        let res = ShellExecuteW(
            HWND::default(),
            PCWSTR(op.as_ptr()),
            PCWSTR(file.as_ptr()),
            par_ptr,
            PCWSTR::null(),
            SW_SHOWNORMAL,
        );
        if (res.0 as isize) <= 32 {
            return Err(format!("실행 실패 (코드 {}): {target}", res.0 as isize));
        }
        Ok(())
    }
}

pub fn set_clipboard(text: &str) -> Result<usize, String> {
    let wide = to_wide(text);
    let byte_len = wide.len() * 2;
    unsafe {
        OpenClipboard(HWND::default()).map_err(|e| format!("클립보드 열기 실패: {e}"))?;
        let res = (|| -> Result<(), String> {
            EmptyClipboard().map_err(|e| format!("클립보드 비우기 실패: {e}"))?;
            let hmem = GlobalAlloc(GMEM_MOVEABLE, byte_len)
                .map_err(|e| format!("클립보드 메모리 할당 실패: {e}"))?;
            let ptr = GlobalLock(hmem) as *mut u16;
            if ptr.is_null() {
                return Err("클립보드 메모리 잠금 실패".into());
            }
            std::ptr::copy_nonoverlapping(wide.as_ptr(), ptr, wide.len());
            let _ = GlobalUnlock(hmem);
            SetClipboardData(CF_UNICODETEXT, HANDLE(hmem.0))
                .map_err(|e| format!("클립보드 데이터 설정 실패: {e}"))?;
            Ok(())
        })();
        let _ = CloseClipboard();
        res?;
    }
    Ok(text.chars().count())
}

fn send_inputs(inputs: &[INPUT]) -> Result<(), String> {
    if inputs.is_empty() {
        return Ok(());
    }
    unsafe {
        let sent = SendInput(inputs, std::mem::size_of::<INPUT>() as i32);
        if sent == 0 {
            return Err("입력 전송에 실패했습니다 (UIPI 권한 제한 또는 시스템 거부).".into());
        }
    }
    Ok(())
}

fn mouse_input(dx: i32, dy: i32, mouse_data: u32, flags: MOUSE_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dx,
                dy,
                mouseData: mouse_data,
                dwFlags: flags,
                ..Default::default()
            },
        },
    }
}

fn mouse_button_flags(button: &str) -> Result<(MOUSE_EVENT_FLAGS, MOUSE_EVENT_FLAGS), String> {
    match button.trim().to_lowercase().as_str() {
        "" | "left" | "l" => Ok((MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)),
        "right" | "r" => Ok((MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)),
        "middle" | "m" => Ok((MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP)),
        other => Err(format!("지원하지 않는 마우스 버튼: {other}")),
    }
}

pub fn mouse_action(
    action: &str,
    dx: i32,
    dy: i32,
    button: &str,
    delta: i32,
) -> Result<String, String> {
    let act = action.trim().to_lowercase();
    match act.as_str() {
        "move" => {
            let cx = dx.clamp(-2000, 2000);
            let cy = dy.clamp(-2000, 2000);
            if cx == 0 && cy == 0 {
                return Ok("move".into());
            }
            send_inputs(&[mouse_input(cx, cy, 0, MOUSEEVENTF_MOVE)])?;
            Ok("move".into())
        }
        "click" => {
            let (down, up) = mouse_button_flags(button)?;
            send_inputs(&[mouse_input(0, 0, 0, down), mouse_input(0, 0, 0, up)])?;
            Ok("click".into())
        }
        "dblclick" | "double_click" | "doubleclick" => {
            let (down, up) = mouse_button_flags(button)?;
            let pair = [mouse_input(0, 0, 0, down), mouse_input(0, 0, 0, up)];
            send_inputs(&pair)?;
            thread::sleep(Duration::from_millis(25));
            send_inputs(&pair)?;
            Ok("dblclick".into())
        }
        "down" => {
            let (down, _) = mouse_button_flags(button)?;
            send_inputs(&[mouse_input(0, 0, 0, down)])?;
            Ok("down".into())
        }
        "up" => {
            let (_, up) = mouse_button_flags(button)?;
            send_inputs(&[mouse_input(0, 0, 0, up)])?;
            Ok("up".into())
        }
        "scroll" | "wheel" => {
            let mut inputs = Vec::with_capacity(2);
            let vdelta = if delta != 0 { delta } else { dy };
            if vdelta != 0 {
                let clamped = vdelta.clamp(-2400, 2400);
                inputs.push(mouse_input(0, 0, clamped as u32, MOUSEEVENTF_WHEEL));
            }
            if dx != 0 {
                let clamped = dx.clamp(-2400, 2400);
                inputs.push(mouse_input(0, 0, clamped as u32, MOUSEEVENTF_HWHEEL));
            }
            if !inputs.is_empty() {
                send_inputs(&inputs)?;
            }
            Ok("scroll".into())
        }
        _ => Err(format!("지원하지 않는 마우스 동작: {action}")),
    }
}

fn is_extended_vk(vk: VIRTUAL_KEY) -> bool {
    matches!(
        vk,
        VK_UP
            | VK_DOWN
            | VK_LEFT
            | VK_RIGHT
            | VK_INSERT
            | VK_DELETE
            | VK_HOME
            | VK_END
            | VK_PRIOR
            | VK_NEXT
            | VK_LWIN
            | VK_SNAPSHOT
    )
}

fn key_input(vk: VIRTUAL_KEY, key_up: bool) -> INPUT {
    let mut flags = KEYBD_EVENT_FLAGS(0);
    if is_extended_vk(vk) {
        flags |= KEYEVENTF_EXTENDEDKEY;
    }
    if key_up {
        flags |= KEYEVENTF_KEYUP;
    }
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: vk,
                dwFlags: flags,
                ..Default::default()
            },
        },
    }
}

fn parse_vk(name: &str) -> Result<VIRTUAL_KEY, String> {
    let k = name.trim().to_lowercase();
    let vk = match k.as_str() {
        "ctrl" | "control" => VK_CONTROL,
        "shift" => VK_SHIFT,
        "alt" | "menu" => VK_MENU,
        "win" | "meta" | "super" | "cmd" => VK_LWIN,
        "enter" | "return" => VK_RETURN,
        "esc" | "escape" => VK_ESCAPE,
        "tab" => VK_TAB,
        "space" | "spacebar" | " " => VK_SPACE,
        "backspace" | "bs" => VK_BACK,
        "delete" | "del" => VK_DELETE,
        "insert" | "ins" => VK_INSERT,
        "home" => VK_HOME,
        "end" => VK_END,
        "pageup" | "pgup" => VK_PRIOR,
        "pagedown" | "pgdn" => VK_NEXT,
        "up" | "arrowup" => VK_UP,
        "down" | "arrowdown" => VK_DOWN,
        "left" | "arrowleft" => VK_LEFT,
        "right" | "arrowright" => VK_RIGHT,
        "f1" => VK_F1,
        "f2" => VK_F2,
        "f3" => VK_F3,
        "f4" => VK_F4,
        "f5" => VK_F5,
        "f6" => VK_F6,
        "f7" => VK_F7,
        "f8" => VK_F8,
        "f9" => VK_F9,
        "f10" => VK_F10,
        "f11" => VK_F11,
        "f12" => VK_F12,
        "printscreen" | "prtsc" => VK_SNAPSHOT,
        "capslock" => VK_CAPITAL,
        "hangul" | "ime" | "kor" => VK_HANGUL,
        "hanja" => VK_HANJA,
        "volumeup" | "volup" => VK_VOLUME_UP,
        "volumedown" | "voldown" => VK_VOLUME_DOWN,
        "mute" => VK_VOLUME_MUTE,
        "playpause" => VK_MEDIA_PLAY_PAUSE,
        "next" => VK_MEDIA_NEXT_TRACK,
        "prev" | "previous" => VK_MEDIA_PREV_TRACK,
        "stop" => VK_MEDIA_STOP,
        "back" | "browser_back" => VK_BROWSER_BACK,
        "forward" | "browser_forward" => VK_BROWSER_FORWARD,
        "refresh" | "browser_refresh" => VK_BROWSER_REFRESH,
        "-" | "minus" => VK_OEM_MINUS,
        "=" | "equal" | "plus" => VK_OEM_PLUS,
        "[" => VK_OEM_4,
        "]" => VK_OEM_6,
        "\\" => VK_OEM_5,
        ";" => VK_OEM_1,
        "'" => VK_OEM_7,
        "," => VK_OEM_COMMA,
        "." => VK_OEM_PERIOD,
        "/" => VK_OEM_2,
        "`" => VK_OEM_3,
        s if s.len() == 1 => {
            let ch = s.chars().next().unwrap();
            if ch.is_ascii_alphabetic() {
                VIRTUAL_KEY(ch.to_ascii_uppercase() as u16)
            } else if ch.is_ascii_digit() {
                VIRTUAL_KEY(ch as u16)
            } else {
                return Err(format!("지원하지 않는 키: {name}"));
            }
        }
        _ => return Err(format!("지원하지 않는 키: {name}")),
    };
    Ok(vk)
}

pub fn key_action(key: &str, modifiers: &[String]) -> Result<String, String> {
    let trimmed = key.trim();
    if trimmed.is_empty() {
        return Err("키 이름이 비어 있습니다.".into());
    }

    let mut vks: Vec<VIRTUAL_KEY> = Vec::new();
    for m in modifiers {
        let mt = m.trim();
        if !mt.is_empty() {
            vks.push(parse_vk(mt)?);
        }
    }

    if trimmed.contains('+') && trimmed.len() > 1 {
        for part in trimmed.split('+') {
            let pt = part.trim();
            if !pt.is_empty() {
                vks.push(parse_vk(pt)?);
            }
        }
    } else {
        vks.push(parse_vk(trimmed)?);
    }

    if vks.is_empty() {
        return Err("유효한 키가 없습니다.".into());
    }

    let mut inputs = Vec::with_capacity(vks.len() * 2);
    for &vk in &vks {
        inputs.push(key_input(vk, false));
    }
    for &vk in vks.iter().rev() {
        inputs.push(key_input(vk, true));
    }

    send_inputs(&inputs)?;
    Ok(trimmed.to_string())
}

pub fn type_text(text: &str, press_enter: bool) -> Result<usize, String> {
    let char_count = text.chars().count();
    if char_count > 4096 {
        return Err("한 번에 최대 4096자까지 입력할 수 있습니다.".into());
    }

    let mut inputs: Vec<INPUT> = Vec::with_capacity(text.len() * 2 + 2);
    for ch in text.chars() {
        match ch {
            '\r' => continue,
            '\n' => {
                inputs.push(key_input(VK_RETURN, false));
                inputs.push(key_input(VK_RETURN, true));
            }
            '\t' => {
                inputs.push(key_input(VK_TAB, false));
                inputs.push(key_input(VK_TAB, true));
            }
            _ => {
                let mut buf = [0u16; 2];
                for &unit in ch.encode_utf16(&mut buf).iter() {
                    inputs.push(INPUT {
                        r#type: INPUT_KEYBOARD,
                        Anonymous: INPUT_0 {
                            ki: KEYBDINPUT {
                                wVk: VIRTUAL_KEY(0),
                                wScan: unit,
                                dwFlags: KEYEVENTF_UNICODE,
                                ..Default::default()
                            },
                        },
                    });
                    inputs.push(INPUT {
                        r#type: INPUT_KEYBOARD,
                        Anonymous: INPUT_0 {
                            ki: KEYBDINPUT {
                                wVk: VIRTUAL_KEY(0),
                                wScan: unit,
                                dwFlags: KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                                ..Default::default()
                            },
                        },
                    });
                }
            }
        }
    }

    if press_enter {
        inputs.push(key_input(VK_RETURN, false));
        inputs.push(key_input(VK_RETURN, true));
    }

    send_inputs(&inputs)?;
    Ok(char_count)
}
