use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs;
use std::path::PathBuf;
use windows::Win32::Security::Cryptography::{BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppPreset {
    pub label: String,
    pub path: String,
    #[serde(default)]
    pub args: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentConfig {
    pub bind: String,
    pub port: u16,
    pub token: String,
    #[serde(default = "default_presets")]
    pub presets: BTreeMap<String, AppPreset>,
}

pub fn default_presets() -> BTreeMap<String, AppPreset> {
    let mut map = BTreeMap::new();
    map.insert(
        "chrome".into(),
        AppPreset {
            label: "Chrome".into(),
            path: "chrome".into(),
            args: vec![],
        },
    );
    map.insert(
        "explorer".into(),
        AppPreset {
            label: "탐색기".into(),
            path: "explorer.exe".into(),
            args: vec![],
        },
    );
    map.insert(
        "notepad".into(),
        AppPreset {
            label: "메모장".into(),
            path: "notepad.exe".into(),
            args: vec![],
        },
    );
    map.insert(
        "terminal".into(),
        AppPreset {
            label: "터미널".into(),
            path: "wt.exe".into(),
            args: vec![],
        },
    );
    map.insert(
        "calc".into(),
        AppPreset {
            label: "계산기".into(),
            path: "calc.exe".into(),
            args: vec![],
        },
    );
    map.insert(
        "vscode".into(),
        AppPreset {
            label: "VS Code".into(),
            path: "code".into(),
            args: vec![],
        },
    );
    map
}

pub fn generate_token() -> String {
    let mut buf = [0u8; 24];
    unsafe {
        let _ = BCryptGenRandom(None, &mut buf, BCRYPT_USE_SYSTEM_PREFERRED_RNG);
    }
    buf.iter().map(|b| format!("{:02x}", b)).collect()
}

pub fn config_path() -> PathBuf {
    if let Ok(appdata) = std::env::var("APPDATA") {
        let dir = PathBuf::from(appdata).join("myhome-pc-agent");
        let _ = fs::create_dir_all(&dir);
        return dir.join("agent_config.json");
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            return parent.join("agent_config.json");
        }
    }
    PathBuf::from("agent_config.json")
}

impl Default for AgentConfig {
    fn default() -> Self {
        Self {
            bind: "0.0.0.0".into(),
            port: 8766,
            token: generate_token(),
            presets: default_presets(),
        }
    }
}

impl AgentConfig {
    pub fn load_or_create() -> Self {
        let path = config_path();
        if let Ok(raw) = fs::read_to_string(&path) {
            if let Ok(mut cfg) = serde_json::from_str::<AgentConfig>(&raw) {
                if cfg.token.trim().is_empty() {
                    cfg.token = generate_token();
                    let _ = cfg.save();
                }
                if cfg.port == 0 {
                    cfg.port = 8766;
                }
                if cfg.bind.trim().is_empty() {
                    cfg.bind = "0.0.0.0".into();
                }
                return cfg;
            }
        }
        let cfg = AgentConfig::default();
        let _ = cfg.save();
        cfg
    }

    pub fn save(&self) -> Result<(), String> {
        let path = config_path();
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).map_err(|e| format!("설정 폴더 생성 실패: {e}"))?;
        }
        let body = serde_json::to_string_pretty(self)
            .map_err(|e| format!("설정 직렬화 실패: {e}"))?;
        fs::write(&path, body).map_err(|e| format!("설정 파일 저장 실패: {e}"))
    }
}
