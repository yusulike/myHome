#![windows_subsystem = "windows"]

mod actions;
mod autostart;
mod config;
mod gui;
mod server;

use actions::SystemMonitor;
use config::AgentConfig;
use server::ServerHandle;
use std::sync::{Arc, RwLock};
use windows::Win32::System::Console::{AttachConsole, ATTACH_PARENT_PROCESS};

fn attach_parent_console() {
    unsafe {
        let _ = AttachConsole(ATTACH_PARENT_PROCESS);
    }
}

fn print_help() {
    println!(
        "myhome-pc-agent v{} — 초경량 Windows PC 원격 제어 에이전트

사용법:
  myhome-pc-agent                       GUI 창 + 시스템 트레이 + HTTP 서버 실행
  myhome-pc-agent --minimized           트레이로 숨긴 상태로 시작 (자동 실행용)
  myhome-pc-agent --headless            창/트레이 없이 HTTP 서버만 실행
  myhome-pc-agent status                현재 PC 상태 JSON 출력
  myhome-pc-agent config show           설정 파일 경로 및 현재 설정 출력
  myhome-pc-agent config rotate-token   인증 토큰 재발급
  myhome-pc-agent autostart <on|off|status>
                                        Windows 로그인 시 자동 실행 설정/확인
  myhome-pc-agent exec <action> [arg]   로컬 동작 직접 실행
    - lock | monitor-off | sleep | shutdown | reboot | cancel-shutdown
    - volume <0-100|up|down|mute|unmute|toggle>
    - media <playpause|next|prev|stop>
    - open-url <https://...>
    - launch <preset>
    - clipboard <text>",
        env!("CARGO_PKG_VERSION")
    );
}

fn run_cli(args: &[String]) -> Result<bool, String> {
    if args.is_empty() {
        return Ok(false);
    }
    match args[0].as_str() {
        "--minimized" | "--tray" | "--headless" => return Ok(false),
        "-h" | "--help" | "help" => {
            attach_parent_console();
            print_help();
            return Ok(true);
        }
        "status" => {
            attach_parent_console();
            let cfg = AgentConfig::load_or_create();
            let mon = SystemMonitor::new();
            std::thread::sleep(std::time::Duration::from_millis(150));
            let snap = mon.snapshot(&cfg);
            println!(
                "{}",
                serde_json::to_string_pretty(&snap).unwrap_or_else(|_| "{}".into())
            );
            return Ok(true);
        }
        "config" => {
            attach_parent_console();
            let sub = args.get(1).map(|s| s.as_str()).unwrap_or("show");
            let mut cfg = AgentConfig::load_or_create();
            match sub {
                "show" => {
                    println!("Config path: {}", config::config_path().display());
                    println!(
                        "{}",
                        serde_json::to_string_pretty(&cfg).unwrap_or_else(|_| "{}".into())
                    );
                }
                "rotate-token" => {
                    cfg.token = config::generate_token();
                    cfg.save()?;
                    println!("새 토큰이 발급되었습니다: {}", cfg.token);
                }
                _ => return Err(format!("알 수 없는 config 하위 명령: {sub}")),
            }
            return Ok(true);
        }
        "autostart" => {
            attach_parent_console();
            let sub = args.get(1).map(|s| s.as_str()).unwrap_or("status");
            match sub {
                "on" | "enable" => {
                    autostart::set_enabled(true)?;
                    println!("Windows 시작 시 자동 실행을 등록했습니다.");
                }
                "off" | "disable" => {
                    autostart::set_enabled(false)?;
                    println!("Windows 시작 시 자동 실행을 해제했습니다.");
                }
                "status" => {
                    println!(
                        "autostart: {}",
                        if autostart::is_enabled() { "enabled" } else { "disabled" }
                    );
                }
                _ => return Err(format!("알 수 없는 autostart 하위 명령: {sub}")),
            }
            return Ok(true);
        }
        "exec" => {
            attach_parent_console();
            let action = args
                .get(1)
                .map(|s| s.as_str())
                .ok_or_else(|| "exec 뒤에 실행할 동작을 입력하세요.".to_string())?;
            let arg = args.get(2).map(|s| s.as_str()).unwrap_or("");
            match action {
                "lock" | "monitor-off" | "monitor_off" | "sleep" | "shutdown" | "reboot"
                | "cancel-shutdown" | "cancel_shutdown" => {
                    let norm = action.replace('-', "_");
                    let msg = actions::power_action(&norm)?;
                    println!("{msg}");
                }
                "volume" => {
                    let (v, m) = if let Ok(n) = arg.parse::<u8>() {
                        actions::set_volume(n)?
                    } else {
                        actions::adjust_volume(arg)?
                    };
                    println!("volume={v}% muted={m}");
                }
                "media" => {
                    let act = actions::media_action(arg)?;
                    println!("media={act}");
                }
                "open-url" => {
                    let url = actions::open_url(arg)?;
                    println!("opened={url}");
                }
                "launch" => {
                    let cfg = AgentConfig::load_or_create();
                    let label = actions::launch_preset(&cfg, arg)?;
                    println!("launched={label}");
                }
                "clipboard" => {
                    let text = args[2..].join(" ");
                    let n = actions::set_clipboard(&text)?;
                    println!("clipboard copied ({n} chars)");
                }
                _ => return Err(format!("지원하지 않는 exec 동작: {action}")),
            }
            return Ok(true);
        }
        other => {
            attach_parent_console();
            return Err(format!("알 수 없는 명령: {other} (--help 참고)"));
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match run_cli(&args) {
        Ok(true) => return,
        Ok(false) => {}
        Err(e) => {
            eprintln!("오류: {e}");
            std::process::exit(1);
        }
    }

    let start_minimized = args.iter().any(|a| a == "--minimized" || a == "--tray");
    let headless = args.iter().any(|a| a == "--headless");

    let cfg = Arc::new(RwLock::new(AgentConfig::load_or_create()));
    let monitor = Arc::new(SystemMonitor::new());
    let server = match ServerHandle::start(Arc::clone(&cfg), Arc::clone(&monitor)) {
        Ok(s) => s,
        Err(e) => {
            attach_parent_console();
            eprintln!("서버 시작 실패: {e}");
            std::process::exit(1);
        }
    };

    if headless {
        attach_parent_console();
        println!("myhome-pc-agent headless 실행 중: http://{}", server.bind_addr);
        loop {
            std::thread::sleep(std::time::Duration::from_secs(60));
        }
    } else if let Err(e) = gui::run_gui(cfg, monitor, server, start_minimized) {
        attach_parent_console();
        eprintln!("GUI 실행 실패: {e}");
        std::process::exit(1);
    }
}
