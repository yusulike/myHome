use crate::actions::{self, SystemMonitor};
use crate::config::AgentConfig;
use serde_json::{json, Value};
use std::io::Read;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, RwLock};
use std::thread::{self, JoinHandle};
use std::time::Duration;
use tiny_http::{Header, Method, Request, Response, Server};

pub struct ServerHandle {
    stop_flag: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
    pub bind_addr: String,
}

impl ServerHandle {
    pub fn start(
        cfg: Arc<RwLock<AgentConfig>>,
        monitor: Arc<SystemMonitor>,
    ) -> Result<Self, String> {
        let bind_addr = {
            let guard = cfg.read().unwrap();
            format!("{}:{}", guard.bind, guard.port)
        };
        let server = Server::http(&bind_addr)
            .map_err(|e| format!("HTTP 서버 바인드 실패 ({bind_addr}): {e}"))?;
        let stop_flag = Arc::new(AtomicBool::new(false));
        let stop_clone = Arc::clone(&stop_flag);

        let join = thread::spawn(move || {
            while !stop_clone.load(Ordering::Relaxed) {
                match server.recv_timeout(Duration::from_millis(250)) {
                    Ok(Some(req)) => {
                        let cfg_req = Arc::clone(&cfg);
                        let mon_req = Arc::clone(&monitor);
                        thread::spawn(move || handle_request(req, cfg_req, mon_req));
                    }
                    Ok(None) => continue,
                    Err(_) => break,
                }
            }
        });

        Ok(Self {
            stop_flag,
            join: Some(join),
            bind_addr,
        })
    }

    pub fn stop(&mut self) {
        self.stop_flag.store(true, Ordering::Relaxed);
        if let Some(j) = self.join.take() {
            let _ = j.join();
        }
    }
}

impl Drop for ServerHandle {
    fn drop(&mut self) {
        self.stop();
    }
}

fn ct_eq(a: &str, b: &str) -> bool {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    if ab.len() != bb.len() {
        return false;
    }
    let mut diff = 0u8;
    for (&x, &y) in ab.iter().zip(bb.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

fn is_authorized_headers(headers: &[Header], expected_token: &str) -> bool {
    for h in headers {
        if h.field.equiv("Authorization") {
            let val = h.value.as_str().trim();
            if let Some(tok) = val.strip_prefix("Bearer ") {
                if ct_eq(tok.trim(), expected_token) {
                    return true;
                }
            }
        }
        if h.field.equiv("X-Agent-Token") {
            if ct_eq(h.value.as_str().trim(), expected_token) {
                return true;
            }
        }
    }
    false
}

fn is_authorized(req: &Request, expected_token: &str) -> bool {
    is_authorized_headers(req.headers(), expected_token)
}

fn respond_json(req: Request, status: u16, body: Value) {
    let payload = body.to_string();
    let mut resp = Response::from_string(payload).with_status_code(status);
    if let Ok(h) = Header::from_bytes("Content-Type", "application/json; charset=utf-8") {
        resp.add_header(h);
    }
    if let Ok(h) = Header::from_bytes("Cache-Control", "no-store") {
        resp.add_header(h);
    }
    let _ = req.respond(resp);
}

const MAX_JSON_BODY_BYTES: u64 = 64 * 1024;

fn read_json_from_reader<R: Read>(reader: R) -> Result<Value, String> {
    let mut raw = String::new();
    reader
        .take(MAX_JSON_BODY_BYTES + 1)
        .read_to_string(&mut raw)
        .map_err(|e| format!("요청 본문 읽기 실패: {e}"))?;
    if raw.len() as u64 > MAX_JSON_BODY_BYTES {
        return Err("요청 본문이 너무 큽니다 (최대 64KB).".into());
    }
    if raw.trim().is_empty() {
        return Ok(json!({}));
    }
    serde_json::from_str(&raw).map_err(|e| format!("JSON 파싱 실패: {e}"))
}

fn read_json_body(req: &mut Request) -> Result<Value, String> {
    read_json_from_reader(req.as_reader())
}

fn handle_request(
    mut req: Request,
    cfg_lock: Arc<RwLock<AgentConfig>>,
    monitor: Arc<SystemMonitor>,
) {
    let url_path = req.url().split('?').next().unwrap_or("/").to_string();
    let method = req.method().clone();

    if method == Method::Get && url_path == "/api/health" {
        respond_json(
            req,
            200,
            json!({
                "ok": true,
                "service": "myhome-pc-agent",
                "version": env!("CARGO_PKG_VERSION")
            }),
        );
        return;
    }

    let cfg = cfg_lock.read().unwrap().clone();
    if !is_authorized(&req, &cfg.token) {
        respond_json(req, 401, json!({ "ok": false, "error": "인증 토큰이 올바르지 않습니다." }));
        return;
    }

    if method == Method::Get && url_path == "/api/status" {
        let st = monitor.snapshot(&cfg);
        respond_json(req, 200, serde_json::to_value(st).unwrap_or(json!({"ok": false})));
        return;
    }

    if method != Method::Post {
        respond_json(req, 404, json!({ "ok": false, "error": "Not found" }));
        return;
    }

    let body = match read_json_body(&mut req) {
        Ok(v) => v,
        Err(e) => {
            respond_json(req, 400, json!({ "ok": false, "error": e }));
            return;
        }
    };

    let result: Result<Value, String> = match url_path.as_str() {
        "/api/power" => {
            let action = body.get("action").and_then(|v| v.as_str()).unwrap_or("");
            actions::power_action(action)
                .map(|msg| json!({ "ok": true, "action": action, "message": msg }))
        }
        "/api/volume" => {
            if let Some(level) = body.get("level").and_then(|v| v.as_u64()) {
                actions::set_volume(level.min(100) as u8)
                    .map(|(vol, muted)| json!({ "ok": true, "volume": vol, "muted": muted }))
            } else {
                let action = body.get("action").and_then(|v| v.as_str()).unwrap_or("");
                actions::adjust_volume(action)
                    .map(|(vol, muted)| json!({ "ok": true, "volume": vol, "muted": muted }))
            }
        }
        "/api/media" => {
            let action = body.get("action").and_then(|v| v.as_str()).unwrap_or("");
            actions::media_action(action).map(|act| json!({ "ok": true, "action": act }))
        }
        "/api/util/url" => {
            let url = body.get("url").and_then(|v| v.as_str()).unwrap_or("");
            actions::open_url(url).map(|opened| json!({ "ok": true, "url": opened }))
        }
        "/api/util/app" => {
            let preset = body.get("preset").and_then(|v| v.as_str()).unwrap_or("");
            actions::launch_preset(&cfg, preset)
                .map(|label| json!({ "ok": true, "preset": preset, "label": label }))
        }
        "/api/util/clipboard" => {
            let text = body.get("text").and_then(|v| v.as_str()).unwrap_or("");
            actions::set_clipboard(text).map(|chars| json!({ "ok": true, "length": chars }))
        }
        "/api/input/mouse" => {
            let action = body.get("action").and_then(|v| v.as_str()).unwrap_or("");
            let dx = body
                .get("dx")
                .and_then(|v| v.as_f64())
                .map(|v| v.round() as i32)
                .unwrap_or(0);
            let dy = body
                .get("dy")
                .and_then(|v| v.as_f64())
                .map(|v| v.round() as i32)
                .unwrap_or(0);
            let button = body.get("button").and_then(|v| v.as_str()).unwrap_or("left");
            let delta = body
                .get("delta")
                .and_then(|v| v.as_f64())
                .map(|v| v.round() as i32)
                .unwrap_or(0);
            actions::mouse_action(action, dx, dy, button, delta)
                .map(|act| json!({ "ok": true, "action": act }))
        }
        "/api/input/key" => {
            let key = body.get("key").and_then(|v| v.as_str()).unwrap_or("");
            let modifiers: Vec<String> = body
                .get("modifiers")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .filter_map(|item| item.as_str().map(|s| s.to_string()))
                        .collect()
                })
                .unwrap_or_default();
            actions::key_action(key, &modifiers).map(|k| json!({ "ok": true, "key": k }))
        }
        "/api/input/text" => {
            let text = body.get("text").and_then(|v| v.as_str()).unwrap_or("");
            let enter = body.get("enter").and_then(|v| v.as_bool()).unwrap_or(false);
            actions::type_text(text, enter)
                .map(|chars| json!({ "ok": true, "length": chars, "enter": enter }))
        }
        _ => {
            respond_json(req, 404, json!({ "ok": false, "error": "Not found" }));
            return;
        }
    };

    match result {
        Ok(val) => respond_json(req, 200, val),
        Err(err) => respond_json(req, 400, json!({ "ok": false, "error": err })),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn make_header(name: &str, value: &str) -> Header {
        Header::from_bytes(name.as_bytes(), value.as_bytes()).expect("valid header")
    }

    #[test]
    fn ct_eq_equal_strings() {
        assert!(ct_eq("secret-token-123", "secret-token-123"));
        assert!(ct_eq("a", "a"));
    }

    #[test]
    fn ct_eq_unequal_same_length_strings() {
        assert!(!ct_eq("secret-token-123", "secret-token-124"));
        assert!(!ct_eq("abcdef", "ABCDEF"));
    }

    #[test]
    fn ct_eq_different_length_strings() {
        assert!(!ct_eq("short", "shorter"));
        assert!(!ct_eq("nonempty", ""));
        assert!(!ct_eq("", "nonempty"));
    }

    #[test]
    fn ct_eq_empty_strings() {
        assert!(ct_eq("", ""));
    }

    #[test]
    fn is_authorized_valid_bearer() {
        let headers = vec![make_header("Authorization", "Bearer my-secret")];
        assert!(is_authorized_headers(&headers, "my-secret"));
    }

    #[test]
    fn is_authorized_valid_bearer_with_whitespace() {
        let headers = vec![make_header("Authorization", "  Bearer   my-secret  ")];
        assert!(is_authorized_headers(&headers, "my-secret"));
    }

    #[test]
    fn is_authorized_wrong_token() {
        let headers = vec![make_header("Authorization", "Bearer wrong-secret")];
        assert!(!is_authorized_headers(&headers, "my-secret"));
    }

    #[test]
    fn is_authorized_missing_header() {
        let headers: Vec<Header> = vec![make_header("Content-Type", "application/json")];
        assert!(!is_authorized_headers(&headers, "my-secret"));
        assert!(!is_authorized_headers(&[], "my-secret"));
    }

    #[test]
    fn is_authorized_non_bearer_scheme() {
        let headers = vec![make_header("Authorization", "Basic my-secret")];
        assert!(!is_authorized_headers(&headers, "my-secret"));

        let headers_lower = vec![make_header("Authorization", "bearer my-secret")];
        assert!(!is_authorized_headers(&headers_lower, "my-secret"));
    }

    #[test]
    fn is_authorized_case_insensitive_header_name() {
        let headers = vec![make_header("authorization", "Bearer my-secret")];
        assert!(is_authorized_headers(&headers, "my-secret"));

        let x_headers = vec![make_header("x-agent-token", "my-secret")];
        assert!(is_authorized_headers(&x_headers, "my-secret"));
    }

    #[test]
    fn is_authorized_x_agent_token_wrong_and_valid() {
        let valid = vec![make_header("X-Agent-Token", "my-secret")];
        assert!(is_authorized_headers(&valid, "my-secret"));

        let wrong = vec![make_header("X-Agent-Token", "other")];
        assert!(!is_authorized_headers(&wrong, "my-secret"));
    }

    #[test]
    fn is_authorized_empty_configured_token_behavior() {
        assert!(!is_authorized_headers(&[], ""));

        // Leading/trailing trim turns "Bearer " into "Bearer", so strip_prefix("Bearer ") fails.
        let bearer_empty = vec![make_header("Authorization", "Bearer ")];
        assert!(!is_authorized_headers(&bearer_empty, ""));

        // X-Agent-Token trims to "" which matches expected_token == "".
        let x_empty = vec![make_header("X-Agent-Token", "")];
        assert!(is_authorized_headers(&x_empty, ""));
    }

    #[test]
    fn read_json_valid_within_limit() {
        let data = br#"{"action":"mute","level":42}"#;
        let parsed = read_json_from_reader(Cursor::new(&data[..])).expect("valid JSON");
        assert_eq!(parsed, json!({ "action": "mute", "level": 42 }));
    }

    #[test]
    fn read_json_empty_or_whitespace_returns_empty_object() {
        let empty = read_json_from_reader(Cursor::new(b"" as &[u8])).expect("empty body");
        assert_eq!(empty, json!({}));

        let ws = read_json_from_reader(Cursor::new(b"   \r\n\t " as &[u8])).expect("whitespace body");
        assert_eq!(ws, json!({}));
    }

    #[test]
    fn read_json_invalid_json_returns_error() {
        let err = read_json_from_reader(Cursor::new(b"{not valid json" as &[u8]))
            .expect_err("invalid JSON should fail");
        assert!(err.contains("JSON 파싱 실패"), "unexpected error: {err}");
    }

    #[test]
    fn read_json_exact_limit_succeeds() {
        let prefix = r#"{"data":""#;
        let suffix = r#""}"#;
        let pad_len = (MAX_JSON_BODY_BYTES as usize) - prefix.len() - suffix.len();
        let payload = format!("{prefix}{}{suffix}", "a".repeat(pad_len));
        assert_eq!(payload.len() as u64, MAX_JSON_BODY_BYTES);

        let parsed = read_json_from_reader(Cursor::new(payload.as_bytes()))
            .expect("exact 64KB payload should succeed");
        assert_eq!(
            parsed.get("data").and_then(|v| v.as_str()).map(|s| s.len()),
            Some(pad_len)
        );
    }

    #[test]
    fn read_json_exceeding_limit_rejected() {
        let prefix = r#"{"data":""#;
        let suffix = r#""}"#;
        let pad_len = (MAX_JSON_BODY_BYTES as usize) - prefix.len() - suffix.len() + 1;
        let payload = format!("{prefix}{}{suffix}", "a".repeat(pad_len));
        assert_eq!(payload.len() as u64, MAX_JSON_BODY_BYTES + 1);

        let err = read_json_from_reader(Cursor::new(payload.as_bytes()))
            .expect_err("payload over 64KB should fail");
        assert!(
            err.contains("요청 본문이 너무 큽니다"),
            "unexpected error: {err}"
        );
    }
}
