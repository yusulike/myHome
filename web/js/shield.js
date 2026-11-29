// --- Shield TV ---
async function refreshStatus() {
  const badge = document.getElementById("statusBadge");
  const topPill = document.getElementById("topShieldPill");
  const topState = document.getElementById("topShieldState");
  const transBadge = document.getElementById("shieldTransportText");
  const errNote = document.getElementById("shieldErrNote");

  try {
    const data = await api("/api/status");
    const hostInput = document.getElementById("hostInput");
    if (!hostInput.value && data.host) hostInput.value = data.host;

    const rv2 = data.remote_v2 || {};
    badge.className = "badge";
    topPill.className = "pill";

    if (rv2.connected) {
      badge.classList.add("online");
      badge.textContent = "Remote v2";
      topPill.classList.add("online");
      topState.textContent = "Remote v2";
      transBadge.className = "badge online";
      transBadge.textContent = "키: Remote v2 (고속)";
    } else if (data.state === "device") {
      badge.classList.add("online");
      badge.textContent = "ADB 연결";
      topPill.classList.add("online");
      topState.textContent = "ADB";
      transBadge.className = "badge";
      transBadge.textContent = "키: ADB (폴백)";
    } else if (data.state === "unauthorized") {
      badge.classList.add("unauth");
      badge.textContent = "ADB 승인 대기";
      topPill.classList.add("warn");
      topState.textContent = "승인 대기";
      transBadge.className = "badge unauth";
      transBadge.textContent = "승인 대기";
    } else {
      badge.classList.add("offline");
      badge.textContent = "오프라인";
      topPill.classList.add("offline");
      topState.textContent = "오프라인";
      transBadge.className = "badge offline";
      transBadge.textContent = "미연결";
    }

    const powerText =
      data.wakefulness ||
      (rv2.is_on === true ? "Awake" : rv2.is_on === false ? "Asleep" : "-");
    const appText = data.foreground_app || rv2.current_app || "-";
    const adbText = `${data.state === "device" ? "연결됨" : data.state} · ${data.host}`;
    document.getElementById("infoApp").textContent = appText;
    document.getElementById("infoApp").title = appText;
    document.getElementById("infoPower").textContent = powerText;
    document.getElementById("infoAdb").textContent = adbText;

    const dashShieldBadge = document.getElementById("dashShieldBadge");
    dashShieldBadge.className = badge.className;
    dashShieldBadge.textContent = badge.textContent;
    document.getElementById("dashShieldApp").textContent = appText;
    document.getElementById("dashShieldApp").title = appText;
    document.getElementById("dashShieldPower").textContent = powerText;
    document.getElementById("dashShieldHost").textContent = adbText;
    dashOnlineState.shield = Boolean(rv2.connected || data.state === "device");
    updateDashSummary();

    if (rv2.last_error) {
      errNote.style.display = "block";
      errNote.textContent = `Remote v2: ${rv2.last_error}`;
    } else {
      errNote.style.display = "none";
    }

    renderPresets(data.presets || {});
  } catch (err) {
    badge.className = "badge offline";
    badge.textContent = "오류";
    topPill.className = "pill offline";
    topState.textContent = "오류";
    const dashShieldBadge = document.getElementById("dashShieldBadge");
    dashShieldBadge.className = "badge offline";
    dashShieldBadge.textContent = "오류";
    dashOnlineState.shield = false;
    updateDashSummary();
    errNote.style.display = "block";
    errNote.textContent = err.message;
  }
}

function renderPresets(presets) {
  const grid = document.getElementById("appsGrid");
  if (grid.childElementCount > 0) return;
  for (const [key, item] of Object.entries(presets)) {
    const btn = document.createElement("button");
    btn.textContent = item.label;
    btn.onclick = () => launchApp(key, item.label);
    grid.appendChild(btn);
  }
}

async function connectShield() {
  const host = document.getElementById("hostInput").value.trim();
  try {
    const res = await api("/api/connect", "POST", { host });
    showToast(res.ok ? "ADB 연결 성공" : res.output);
  } catch (err) {
    showToast(err.message, "err");
  } finally {
    refreshStatus();
  }
}

async function sendKey(key) {
  try {
    const res = await api("/api/key", "POST", { key });
    const tag = res.transport === "remote_v2" ? "v2" : "ADB";
    showToast(`키 전송 [${tag}]: ${key}`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function startAtvPair() {
  const host = document.getElementById("hostInput").value.trim();
  showToast("Shield TV에 PIN 요청 중...", "info");
  try {
    await api("/api/atv/pair/start", "POST", { host });
    showToast("TV 화면의 6자리 PIN을 입력해 주세요", "info");
    document.getElementById("atvPinInput").focus();
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function finishAtvPair() {
  const input = document.getElementById("atvPinInput");
  const code = input.value.trim();
  if (!code) {
    showToast("TV 화면의 6자리 PIN을 입력하세요", "err");
    input.focus();
    return;
  }
  showToast("PIN 확인 및 연결 중...", "info");
  try {
    await api("/api/atv/pair/finish", "POST", { code });
    input.value = "";
    showToast("Remote v2 페어링 완료");
    refreshStatus();
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function connectAtv() {
  const host = document.getElementById("hostInput").value.trim();
  showToast("Remote v2 연결 중...", "info");
  try {
    await api("/api/atv/connect", "POST", { host });
    showToast("Remote v2 연결됨");
    refreshStatus();
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendText() {
  const input = document.getElementById("textInput");
  const text = input.value;
  if (!text) return;
  try {
    await api("/api/text", "POST", { text });
    input.value = "";
    showToast("텍스트 전송 완료");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function launchApp(app, label) {
  try {
    await api("/api/app", "POST", { app });
    showToast(`${label || app} 실행`);
    setTimeout(refreshStatus, 1200);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function launchCustomPkg() {
  const pkg = document.getElementById("pkgInput").value.trim();
  if (pkg) launchApp(pkg, pkg);
}

async function takeScreenshot() {
  const img = document.getElementById("screenPreview");
  const empty = document.getElementById("screenEmpty");
  showToast("화면 캡처 중...", "info");
  const res = await apiFetch(`/api/screenshot?t=${Date.now()}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: "캡처 실패" }));
    showToast(err.error || "캡처 실패", "err");
    return;
  }
  const blob = await res.blob();
  img.src = URL.createObjectURL(blob);
  img.style.display = "block";
  empty.style.display = "none";
  showToast("캡처 완료");
}

function hideScreenshot() {
  document.getElementById("screenPreview").style.display = "none";
  document.getElementById("screenEmpty").style.display = "block";
}

async function discoverShield() {
  showToast("LAN에서 Android TV / Shield 탐색 중...", "info");
  try {
    const res = await api("/api/shield/discover");
    const sel = document.getElementById("shieldSelect");
    sel.innerHTML = `<option value="">탐색된 Android TV (${res.devices.length})</option>`;
    for (const d of res.devices) {
      const opt = document.createElement("option");
      opt.value = JSON.stringify({ host: d.host, name: d.name });
      opt.textContent = `${d.name} (${d.host})`;
      sel.appendChild(opt);
    }
    showToast(`${res.devices.length}대 Android TV 발견`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function onSelectShieldDevice() {
  const val = document.getElementById("shieldSelect").value;
  if (!val) return;
  const dev = JSON.parse(val);
  document.getElementById("hostInput").value = dev.host;
  showToast(`Shield IP 선택됨: ${dev.host} (페어링 시작 또는 연결을 누르세요)`);
}

// Keyboard shortcuts for Shield
document.addEventListener("keydown", (e) => {
  if (typeof authModalOpen !== "undefined" && authModalOpen) {
    if (e.key === "Escape") closeAuthModal();
    return;
  }
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  const map = {
    ArrowUp: "up",
    ArrowDown: "down",
    ArrowLeft: "left",
    ArrowRight: "right",
    Enter: "ok",
    Escape: "back",
    Backspace: "back",
    " ": "playpause",
    h: "home",
    H: "home",
    m: "mute",
    M: "mute",
    "+": "volup",
    "=": "volup",
    "-": "voldown",
  };
  if (map[e.key]) {
    e.preventDefault();
    sendKey(map[e.key]);
  }
});
