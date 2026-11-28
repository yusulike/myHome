use crate::actions::{self, SystemMonitor};
use crate::autostart;
use crate::config::{self, AgentConfig};
use crate::server::ServerHandle;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::{Arc, OnceLock, RwLock};
use windows::core::PCWSTR;
use windows::Win32::Foundation::{HINSTANCE, HWND, LPARAM, LRESULT, POINT, WPARAM};
use windows::Win32::Graphics::Gdi::{
    CreateFontW, GetStockObject, COLOR_WINDOW, DEFAULT_CHARSET, DEFAULT_GUI_FONT, HBRUSH, HFONT,
    OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, DEFAULT_PITCH, FF_DONTCARE,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::Controls::{BST_CHECKED, BST_UNCHECKED};

const BM_GETCHECK: u32 = 0x00F0;
const BM_SETCHECK: u32 = 0x00F1;
const BS_PUSHBUTTON: u32 = 0x0000;
const BS_AUTOCHECKBOX: u32 = 0x0003;
const BS_GROUPBOX: u32 = 0x0007;
const ES_AUTOHSCROLL: u32 = 0x0080;
const ES_READONLY: u32 = 0x0800;
const SS_LEFT: u32 = 0x0000;
use windows::Win32::UI::Shell::{
    Shell_NotifyIconW, NIF_ICON, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE, NOTIFYICONDATAW,
};
use windows::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, CreatePopupMenu, CreateWindowExW, DefWindowProcW, DestroyMenu, DestroyWindow,
    DispatchMessageW, GetCursorPos, GetMessageW, GetWindowTextLengthW, GetWindowTextW,
    KillTimer, LoadCursorW, LoadIconW, MessageBoxW, PostQuitMessage, RegisterClassExW,
    SendMessageW, SetForegroundWindow, SetTimer, SetWindowTextW, ShowWindow, TrackPopupMenu,
    TranslateMessage, CW_USEDEFAULT, HMENU, IDC_ARROW, IDI_APPLICATION, MB_ICONERROR,
    MB_ICONINFORMATION, MB_OK, MF_SEPARATOR, MF_STRING, MSG, SW_HIDE, SW_RESTORE, SW_SHOW,
    TPM_BOTTOMALIGN, TPM_LEFTALIGN, WINDOW_EX_STYLE, WINDOW_STYLE, WM_APP, WM_CLOSE, WM_COMMAND,
    WM_DESTROY, WM_LBUTTONDBLCLK, WM_LBUTTONUP, WM_RBUTTONUP, WM_SETFONT, WM_TIMER, WNDCLASSEXW,
    WS_BORDER, WS_CAPTION, WS_CHILD, WS_MINIMIZEBOX, WS_SYSMENU, WS_TABSTOP, WS_VISIBLE,
};

const WM_TRAYICON: u32 = WM_APP + 1;
const TIMER_REFRESH: usize = 1;

const ID_EDIT_PORT: isize = 101;
const ID_EDIT_TOKEN: isize = 102;
const ID_BTN_COPY_TOKEN: isize = 103;
const ID_BTN_ROTATE_TOKEN: isize = 104;
const ID_CHK_AUTOSTART: isize = 105;
const ID_BTN_OPEN_CFG: isize = 106;
const ID_BTN_RELOAD: isize = 107;
const ID_BTN_SAVE: isize = 108;
const ID_BTN_HIDE: isize = 109;
const ID_BTN_EXIT: isize = 110;

const ID_TRAY_SHOW: usize = 201;
const ID_TRAY_CFG: usize = 202;
const ID_TRAY_EXIT: usize = 203;

struct AppState {
    cfg: Arc<RwLock<AgentConfig>>,
    monitor: Arc<SystemMonitor>,
    server: RwLock<Option<ServerHandle>>,
    hwnd_status: RwLock<HWND>,
    hwnd_port: RwLock<HWND>,
    hwnd_token: RwLock<HWND>,
    hwnd_autostart: RwLock<HWND>,
}

unsafe impl Send for AppState {}
unsafe impl Sync for AppState {}

static STATE: OnceLock<Arc<AppState>> = OnceLock::new();

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

fn set_text(hwnd: HWND, text: &str) {
    let w = to_wide(text);
    unsafe {
        let _ = SetWindowTextW(hwnd, PCWSTR(w.as_ptr()));
    }
}

fn get_text(hwnd: HWND) -> String {
    unsafe {
        let len = GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return String::new();
        }
        let mut buf = vec![0u16; (len + 1) as usize];
        let copied = GetWindowTextW(hwnd, &mut buf);
        String::from_utf16_lossy(&buf[..copied as usize])
    }
}

fn show_msg(hwnd: HWND, title: &str, body: &str, is_error: bool) {
    let t = to_wide(title);
    let b = to_wide(body);
    let flags = MB_OK | if is_error { MB_ICONERROR } else { MB_ICONINFORMATION };
    unsafe {
        let _ = MessageBoxW(hwnd, PCWSTR(b.as_ptr()), PCWSTR(t.as_ptr()), flags);
    }
}

fn format_uptime(secs: u64) -> String {
    let d = secs / 86400;
    let h = (secs % 86400) / 3600;
    let m = (secs % 3600) / 60;
    if d > 0 {
        format!("{d}일 {h}시간 {m}분")
    } else if h > 0 {
        format!("{h}시간 {m}분")
    } else {
        format!("{m}분")
    }
}

fn refresh_status_label(st: &AppState) {
    let cfg = st.cfg.read().unwrap().clone();
    let snap = st.monitor.snapshot(&cfg);
    let running = st.server.read().unwrap().is_some();
    let vol_str = match (snap.volume, snap.muted) {
        (Some(v), Some(true)) => format!("{v}% (음소거)"),
        (Some(v), _) => format!("{v}%"),
        _ => "알 수 없음".into(),
    };
    let text = format!(
        "서버 상태: {} (:{})  |  LAN IP: {}\r\nCPU: {:.1}%  |  RAM: {:.1} / {:.1} GB ({:.0}%)\r\n가동시간: {}  |  볼륨: {}  |  프리셋: {}개",
        if running { "실행 중" } else { "중지됨" },
        cfg.port,
        snap.lan_ip,
        snap.cpu_percent,
        snap.ram_used_gb,
        snap.ram_total_gb,
        snap.ram_percent,
        format_uptime(snap.uptime_seconds),
        vol_str,
        cfg.presets.len()
    );
    let hwnd = *st.hwnd_status.read().unwrap();
    if !hwnd.0.is_null() {
        set_text(hwnd, &text);
    }
}

fn add_tray_icon(hwnd: HWND) {
    unsafe {
        let mut nid = NOTIFYICONDATAW::default();
        nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
        nid.uCallbackMessage = WM_TRAYICON;
        nid.hIcon = LoadIconW(HINSTANCE::default(), IDI_APPLICATION).unwrap_or_default();
        let tip = to_wide("myHome PC Agent (클릭하여 열기)");
        for (dst, &src) in nid.szTip.iter_mut().zip(tip.iter()) {
            *dst = src;
        }
        let _ = Shell_NotifyIconW(NIM_ADD, &nid);
    }
}

fn remove_tray_icon(hwnd: HWND) {
    unsafe {
        let mut nid = NOTIFYICONDATAW::default();
        nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        let _ = Shell_NotifyIconW(NIM_DELETE, &nid);
    }
}

fn show_tray_menu(hwnd: HWND) {
    unsafe {
        if let Ok(menu) = CreatePopupMenu() {
            let s_open = to_wide("창 열기");
            let s_cfg = to_wide("설정 파일 열기");
            let s_exit = to_wide("종료");
            let _ = AppendMenuW(menu, MF_STRING, ID_TRAY_SHOW, PCWSTR(s_open.as_ptr()));
            let _ = AppendMenuW(menu, MF_STRING, ID_TRAY_CFG, PCWSTR(s_cfg.as_ptr()));
            let _ = AppendMenuW(menu, MF_SEPARATOR, 0, PCWSTR::null());
            let _ = AppendMenuW(menu, MF_STRING, ID_TRAY_EXIT, PCWSTR(s_exit.as_ptr()));
            let mut pt = POINT::default();
            let _ = GetCursorPos(&mut pt);
            let _ = SetForegroundWindow(hwnd);
            let _ = TrackPopupMenu(
                menu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            );
            let _ = DestroyMenu(menu);
        }
    }
}

unsafe extern "system" fn wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_TIMER => {
            if wparam.0 == TIMER_REFRESH {
                if let Some(st) = STATE.get() {
                    refresh_status_label(st);
                }
            }
            LRESULT(0)
        }
        WM_TRAYICON => {
            let evt = lparam.0 as u32;
            if evt == WM_LBUTTONUP || evt == WM_LBUTTONDBLCLK {
                let _ = ShowWindow(hwnd, SW_RESTORE);
                let _ = ShowWindow(hwnd, SW_SHOW);
                let _ = SetForegroundWindow(hwnd);
            } else if evt == WM_RBUTTONUP {
                show_tray_menu(hwnd);
            }
            LRESULT(0)
        }
        WM_COMMAND => {
            let id = (wparam.0 & 0xffff) as usize;
            if let Some(st) = STATE.get() {
                match id as isize {
                    ID_BTN_COPY_TOKEN => {
                        let tok = st.cfg.read().unwrap().token.clone();
                        match actions::set_clipboard(&tok) {
                            Ok(_) => show_msg(hwnd, "복사 완료", "인증 토큰을 클립보드에 복사했습니다.", false),
                            Err(e) => show_msg(hwnd, "오류", &e, true),
                        }
                    }
                    ID_BTN_ROTATE_TOKEN => {
                        let new_tok = config::generate_token();
                        {
                            let mut cfg = st.cfg.write().unwrap();
                            cfg.token = new_tok.clone();
                            let _ = cfg.save();
                        }
                        let h_tok = *st.hwnd_token.read().unwrap();
                        set_text(h_tok, &new_tok);
                        show_msg(
                            hwnd,
                            "토큰 재발급",
                            "새 인증 토큰이 생성 및 저장되었습니다.\nmyHome 웹 설정에도 새 토큰을 입력해 주세요.",
                            false,
                        );
                    }
                    ID_BTN_OPEN_CFG => {
                        let path = config::config_path();
                        let _ = actions::shell_open(&path.to_string_lossy(), None);
                    }
                    ID_BTN_RELOAD => {
                        let loaded = AgentConfig::load_or_create();
                        let old_port = st.cfg.read().unwrap().port;
                        let new_port = loaded.port;
                        {
                            let mut cfg = st.cfg.write().unwrap();
                            *cfg = loaded.clone();
                        }
                        set_text(*st.hwnd_port.read().unwrap(), &loaded.port.to_string());
                        set_text(*st.hwnd_token.read().unwrap(), &loaded.token);
                        if old_port != new_port {
                            restart_server(hwnd, st);
                        }
                        refresh_status_label(st);
                        show_msg(hwnd, "리로드 완료", "agent_config.json 설정을 다시 불러왔습니다.", false);
                    }
                    ID_BTN_SAVE => {
                        let port_str = get_text(*st.hwnd_port.read().unwrap());
                        let parsed_port = match port_str.trim().parse::<u16>() {
                            Ok(p) if p >= 1024 => p,
                            _ => {
                                show_msg(hwnd, "입력 오류", "포트는 1024~65535 사이 숫자여야 합니다.", true);
                                return LRESULT(0);
                            }
                        };
                        let h_auto = *st.hwnd_autostart.read().unwrap();
                        let want_auto =
                            SendMessageW(h_auto, BM_GETCHECK, WPARAM(0), LPARAM(0)).0 as u32
                                == BST_CHECKED.0;
                        if let Err(e) = autostart::set_enabled(want_auto) {
                            show_msg(hwnd, "자동 실행 오류", &e, true);
                        }

                        let old_port = st.cfg.read().unwrap().port;
                        let save_res = {
                            let mut cfg = st.cfg.write().unwrap();
                            cfg.port = parsed_port;
                            cfg.save()
                        };
                        if let Err(e) = save_res {
                            show_msg(hwnd, "저장 오류", &e, true);
                            return LRESULT(0);
                        }
                        if old_port != parsed_port {
                            restart_server(hwnd, st);
                        }
                        refresh_status_label(st);
                        show_msg(hwnd, "저장 완료", "설정이 저장 및 적용되었습니다.", false);
                    }
                    ID_BTN_HIDE => {
                        let _ = ShowWindow(hwnd, SW_HIDE);
                    }
                    ID_BTN_EXIT => {
                        let _ = DestroyWindow(hwnd);
                    }
                    _ => match id {
                        ID_TRAY_SHOW => {
                            let _ = ShowWindow(hwnd, SW_RESTORE);
                            let _ = ShowWindow(hwnd, SW_SHOW);
                            let _ = SetForegroundWindow(hwnd);
                        }
                        ID_TRAY_CFG => {
                            let path = config::config_path();
                            let _ = actions::shell_open(&path.to_string_lossy(), None);
                        }
                        ID_TRAY_EXIT => {
                            let _ = DestroyWindow(hwnd);
                        }
                        _ => {}
                    },
                }
            }
            LRESULT(0)
        }
        WM_CLOSE => {
            // Hide to tray instead of quitting
            let _ = ShowWindow(hwnd, SW_HIDE);
            LRESULT(0)
        }
        WM_DESTROY => {
            let _ = KillTimer(hwnd, TIMER_REFRESH);
            remove_tray_icon(hwnd);
            if let Some(st) = STATE.get() {
                if let Some(mut srv) = st.server.write().unwrap().take() {
                    srv.stop();
                }
            }
            PostQuitMessage(0);
            LRESULT(0)
        }
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

fn restart_server(hwnd: HWND, st: &AppState) {
    let mut guard = st.server.write().unwrap();
    if let Some(mut old) = guard.take() {
        old.stop();
    }
    match ServerHandle::start(Arc::clone(&st.cfg), Arc::clone(&st.monitor)) {
        Ok(srv) => *guard = Some(srv),
        Err(e) => show_msg(hwnd, "서버 재시작 실패", &e, true),
    }
}

fn create_ui_font() -> HFONT {
    unsafe {
        let face = to_wide("Malgun Gothic");
        let f = CreateFontW(
            -14,
            0,
            0,
            0,
            400,
            0,
            0,
            0,
            DEFAULT_CHARSET.0 as u32,
            OUT_DEFAULT_PRECIS.0 as u32,
            CLIP_DEFAULT_PRECIS.0 as u32,
            CLEARTYPE_QUALITY.0 as u32,
            (DEFAULT_PITCH.0 | FF_DONTCARE.0) as u32,
            PCWSTR(face.as_ptr()),
        );
        if f.0.is_null() {
            HFONT(GetStockObject(DEFAULT_GUI_FONT).0)
        } else {
            f
        }
    }
}

unsafe fn create_ctrl(
    class: &str,
    text: &str,
    style: u32,
    ex_style: u32,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    parent: HWND,
    id: isize,
    hinst: HINSTANCE,
    font: HFONT,
) -> HWND {
    let cls = to_wide(class);
    let txt = to_wide(text);
    let hwnd = CreateWindowExW(
        WINDOW_EX_STYLE(ex_style),
        PCWSTR(cls.as_ptr()),
        PCWSTR(txt.as_ptr()),
        WINDOW_STYLE(style),
        x,
        y,
        w,
        h,
        parent,
        HMENU(id as *mut _),
        hinst,
        None,
    )
    .unwrap_or_default();
    if !hwnd.0.is_null() {
        let _ = SendMessageW(hwnd, WM_SETFONT, WPARAM(font.0 as usize), LPARAM(1));
    }
    hwnd
}

pub fn run_gui(
    cfg: Arc<RwLock<AgentConfig>>,
    monitor: Arc<SystemMonitor>,
    server: ServerHandle,
    start_minimized: bool,
) -> Result<(), String> {
    let state = Arc::new(AppState {
        cfg: Arc::clone(&cfg),
        monitor: Arc::clone(&monitor),
        server: RwLock::new(Some(server)),
        hwnd_status: RwLock::new(HWND::default()),
        hwnd_port: RwLock::new(HWND::default()),
        hwnd_token: RwLock::new(HWND::default()),
        hwnd_autostart: RwLock::new(HWND::default()),
    });
    let _ = STATE.set(Arc::clone(&state));

    unsafe {
        let hinst: HINSTANCE = GetModuleHandleW(None)
            .map_err(|e| format!("모듈 핸들 획득 실패: {e}"))?
            .into();
        let cls_name = to_wide("myHomePCAgentWnd");
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            lpfnWndProc: Some(wnd_proc),
            hInstance: hinst,
            hCursor: LoadCursorW(HINSTANCE::default(), IDC_ARROW).unwrap_or_default(),
            hIcon: LoadIconW(HINSTANCE::default(), IDI_APPLICATION).unwrap_or_default(),
            hbrBackground: HBRUSH((COLOR_WINDOW.0 + 1) as *mut _),
            lpszClassName: PCWSTR(cls_name.as_ptr()),
            ..Default::default()
        };
        RegisterClassExW(&wc);

        let title = to_wide("myHome PC Agent");
        let style = WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
        let hwnd = CreateWindowExW(
            WINDOW_EX_STYLE(0),
            PCWSTR(cls_name.as_ptr()),
            PCWSTR(title.as_ptr()),
            style,
            CW_USEDEFAULT,
            CW_USEDEFAULT,
            490,
            355,
            HWND::default(),
            HMENU::default(),
            hinst,
            None,
        )
        .map_err(|e| format!("메인 창 생성 실패: {e}"))?;

        let font = create_ui_font();
        let cur_cfg = cfg.read().unwrap().clone();

        // Status GroupBox
        let _ = create_ctrl(
            "BUTTON",
            "실시간 상태",
            WS_CHILD.0 | WS_VISIBLE.0 | BS_GROUPBOX as u32,
            0,
            14,
            12,
            446,
            92,
            hwnd,
            0,
            hinst,
            font,
        );
        let h_status = create_ctrl(
            "STATIC",
            "상태 불러오는 중...",
            WS_CHILD.0 | WS_VISIBLE.0 | SS_LEFT,
            0,
            26,
            34,
            422,
            60,
            hwnd,
            0,
            hinst,
            font,
        );
        *state.hwnd_status.write().unwrap() = h_status;

        // Settings GroupBox
        let _ = create_ctrl(
            "BUTTON",
            "에이전트 설정",
            WS_CHILD.0 | WS_VISIBLE.0 | BS_GROUPBOX,
            0,
            14,
            114,
            446,
            150,
            hwnd,
            0,
            hinst,
            font,
        );

        let _ = create_ctrl(
            "STATIC",
            "포트",
            WS_CHILD.0 | WS_VISIBLE.0 | SS_LEFT,
            0,
            28,
            142,
            60,
            22,
            hwnd,
            0,
            hinst,
            font,
        );
        let h_port = create_ctrl(
            "EDIT",
            &cur_cfg.port.to_string(),
            WS_CHILD.0 | WS_VISIBLE.0 | WS_BORDER.0 | WS_TABSTOP.0 | ES_AUTOHSCROLL,
            0,
            96,
            138,
            90,
            24,
            hwnd,
            ID_EDIT_PORT,
            hinst,
            font,
        );
        *state.hwnd_port.write().unwrap() = h_port;

        let _ = create_ctrl(
            "BUTTON",
            "설정 파일 열기",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON,
            0,
            258,
            136,
            102,
            26,
            hwnd,
            ID_BTN_OPEN_CFG,
            hinst,
            font,
        );
        let _ = create_ctrl(
            "BUTTON",
            "리로드",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON,
            0,
            366,
            136,
            78,
            26,
            hwnd,
            ID_BTN_RELOAD,
            hinst,
            font,
        );

        let _ = create_ctrl(
            "STATIC",
            "인증 토큰",
            WS_CHILD.0 | WS_VISIBLE.0 | SS_LEFT,
            0,
            28,
            178,
            64,
            22,
            hwnd,
            0,
            hinst,
            font,
        );
        let h_token = create_ctrl(
            "EDIT",
            &cur_cfg.token,
            WS_CHILD.0 | WS_VISIBLE.0 | WS_BORDER.0 | ES_AUTOHSCROLL | ES_READONLY,
            0,
            96,
            174,
            220,
            24,
            hwnd,
            ID_EDIT_TOKEN,
            hinst,
            font,
        );
        *state.hwnd_token.write().unwrap() = h_token;

        let _ = create_ctrl(
            "BUTTON",
            "복사",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON,
            0,
            322,
            173,
            56,
            26,
            hwnd,
            ID_BTN_COPY_TOKEN,
            hinst,
            font,
        );
        let _ = create_ctrl(
            "BUTTON",
            "재생성",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON,
            0,
            384,
            173,
            60,
            26,
            hwnd,
            ID_BTN_ROTATE_TOKEN,
            hinst,
            font,
        );

        let h_auto = create_ctrl(
            "BUTTON",
            "Windows 로그인 시 자동 실행 (트레이로 시작)",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_AUTOCHECKBOX,
            0,
            28,
            218,
            340,
            24,
            hwnd,
            ID_CHK_AUTOSTART,
            hinst,
            font,
        );
        let check_val = if autostart::is_enabled() {
            BST_CHECKED.0 as usize
        } else {
            BST_UNCHECKED.0 as usize
        };
        let _ = SendMessageW(h_auto, BM_SETCHECK, WPARAM(check_val), LPARAM(0));
        *state.hwnd_autostart.write().unwrap() = h_auto;

        // Bottom Buttons
        let _ = create_ctrl(
            "BUTTON",
            "저장 및 적용",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON as u32,
            0,
            14,
            276,
            130,
            30,
            hwnd,
            ID_BTN_SAVE,
            hinst,
            font,
        );
        let _ = create_ctrl(
            "BUTTON",
            "트레이로 숨기기",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON as u32,
            0,
            222,
            276,
            136,
            30,
            hwnd,
            ID_BTN_HIDE,
            hinst,
            font,
        );
        let _ = create_ctrl(
            "BUTTON",
            "종료",
            WS_CHILD.0 | WS_VISIBLE.0 | WS_TABSTOP.0 | BS_PUSHBUTTON as u32,
            0,
            366,
            276,
            94,
            30,
            hwnd,
            ID_BTN_EXIT,
            hinst,
            font,
        );

        add_tray_icon(hwnd);
        refresh_status_label(&state);
        let _ = SetTimer(hwnd, TIMER_REFRESH, 2000, None);

        if !start_minimized {
            let _ = ShowWindow(hwnd, SW_SHOW);
        }

        let mut msg = MSG::default();
        while GetMessageW(&mut msg, HWND::default(), 0, 0).as_bool() {
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    Ok(())
}
