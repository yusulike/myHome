// --- Windows PC ---
function formatUptime(secs) {
  if (secs === null || secs === undefined) return "-";
  const d = Math.floor(secs / 86400);
  const h = Math.floor((secs % 86400) / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (d > 0) return `${d}일 ${h}시간 ${m}분`;
  if (h > 0) return `${h}시간 ${m}분`;
  return `${m}분`;
}

function renderPcStatus(data) {
  const badge = document.getElementById("pcBadge");
  const topPill = document.getElementById("topPcPill");
  const topState = document.getElementById("topPcState");
  const errNote = document.getElementById("pcErrNote");
  const hostIn = document.getElementById("pcHostInput");
  const portIn = document.getElementById("pcPortInput");
  const macIn = document.getElementById("pcMacInput");

  if (data.host && !hostIn.value) hostIn.value = data.host;
  if (data.port && !portIn.value) portIn.value = data.port;
  if (data.mac && !macIn.value) macIn.value = data.mac;

  badge.className = "badge";
  topPill.className = "pill";

  const dashPcBadge = document.getElementById("dashPcBadge");
  if (data.online) {
    badge.classList.add("pc-on");
    badge.textContent = "온라인";
    topPill.classList.add("pc-online");
    topState.textContent = `CPU ${Math.round(data.cpu_percent || 0)}%`;
    const hostText = `${data.hostname || "PC"} · ${data.host}`;
    const resText = `CPU ${data.cpu_percent ?? "-"}% · RAM ${data.ram_used_gb ?? "-"}/${data.ram_total_gb ?? "-"}GB`;
    const upText = formatUptime(data.uptime_seconds);
    document.getElementById("pcInfoHost").textContent = hostText;
    document.getElementById("pcInfoRes").textContent = resText;
    document.getElementById("pcInfoUptime").textContent = upText;

    dashPcBadge.className = "badge pc-on";
    dashPcBadge.textContent = "온라인";
    document.getElementById("dashPcHost").textContent = hostText;
    document.getElementById("dashPcRes").textContent = resText;
    document.getElementById("dashPcUptime").textContent = upText;

    if (data.volume !== null && data.volume !== undefined) {
      document.getElementById("pcVolSlider").value = data.volume;
      document.getElementById("pcVolVal").textContent = `${data.volume}%`;
      document.getElementById("dashPcVolSlider").value = data.volume;
      document.getElementById("dashPcVolVal").textContent = `${data.volume}%`;
    }
    document.getElementById("pcMuteBtn").style.color = data.muted ? "var(--danger)" : "";
    const dashPcMute = document.getElementById("dashPcMuteBtn");
    dashPcMute.textContent = data.muted ? "🔇" : "🔊";
    dashPcMute.style.color = data.muted ? "var(--danger)" : "";
    dashOnlineState.pc = true;
    updateDashSummary();

    const grid = document.getElementById("pcPresetsGrid");
    grid.innerHTML = "";
    for (const p of data.presets || []) {
      const btn = document.createElement("button");
      btn.textContent = p.label || p.id;
      btn.onclick = () => launchPcApp(p.id, p.label || p.id);
      grid.appendChild(btn);
    }
    errNote.style.display = "none";
  } else {
    badge.classList.add("offline");
    badge.textContent = "오프라인";
    topPill.classList.add("offline");
    topState.textContent = "오프라인";
    const hostText = data.host || "미설정";
    document.getElementById("pcInfoHost").textContent = hostText;
    document.getElementById("pcInfoRes").textContent = "-";
    document.getElementById("pcInfoUptime").textContent = "-";
    dashPcBadge.className = "badge offline";
    dashPcBadge.textContent = "오프라인";
    document.getElementById("dashPcHost").textContent = hostText;
    document.getElementById("dashPcRes").textContent = "-";
    document.getElementById("dashPcUptime").textContent = "-";
    document.getElementById("dashPcVolVal").textContent = "-";
    dashOnlineState.pc = false;
    updateDashSummary();
    if (data.error) {
      errNote.style.display = "block";
      errNote.textContent = data.error;
    } else {
      errNote.style.display = "none";
    }
  }
}

async function refreshPcStatus() {
  try {
    const data = await api("/api/pc/status");
    renderPcStatus(data);
  } catch (err) {
    document.getElementById("pcBadge").className = "badge offline";
    document.getElementById("pcBadge").textContent = "오류";
    document.getElementById("pcErrNote").style.display = "block";
    document.getElementById("pcErrNote").textContent = err.message;
  }
}

async function discoverPc() {
  showToast("LAN에서 PC 에이전트 탐색 중...", "info");
  try {
    const res = await api("/api/pc/discover");
    const sel = document.getElementById("pcSelect");
    sel.innerHTML = `<option value="">탐색된 PC 에이전트 (${res.devices.length})</option>`;
    for (const d of res.devices) {
      const opt = document.createElement("option");
      opt.value = JSON.stringify({ host: d.host, port: d.port, mac: d.mac || "" });
      const macLabel = d.mac ? ` / ${d.mac}` : "";
      opt.textContent = `${d.host}:${d.port}${macLabel}`;
      sel.appendChild(opt);
    }
    showToast(`${res.devices.length}대 PC 에이전트 발견`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function onSelectPcDevice() {
  const val = document.getElementById("pcSelect").value;
  if (!val) return;
  const dev = JSON.parse(val);
  document.getElementById("pcHostInput").value = dev.host;
  document.getElementById("pcPortInput").value = dev.port || 8766;
  if (dev.mac) document.getElementById("pcMacInput").value = dev.mac;
  showToast(`PC 선택됨: ${dev.host}${dev.mac ? ` (MAC ${dev.mac})` : ""}`);
}

async function savePcConfig() {
  const host = document.getElementById("pcHostInput").value.trim();
  const port = Number(document.getElementById("pcPortInput").value || 8766);
  const mac = document.getElementById("pcMacInput").value.trim();
  const token = document.getElementById("pcTokenInput").value.trim();
  showToast("PC 설정 저장 중...", "info");
  try {
    const data = await api("/api/pc/config", "POST", { host, port, mac, token });
    document.getElementById("pcTokenInput").value = "";
    renderPcStatus(data);
    showToast(data.online ? "PC 연결 완료" : "PC 설정 저장됨 (오프라인)");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendPcWol() {
  showToast("Wake-on-LAN 패킷 전송 중...", "info");
  try {
    const res = await api("/api/pc/wol", "POST", {});
    showToast(res.message || "WoL 전송 완료");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendPcPower(action, needConfirm = false) {
  const labels = {
    lock: "화면 잠금",
    monitor_off: "모니터 끄기",
    sleep: "절전 모드",
    reboot: "재부팅",
    shutdown: "종료",
    cancel_shutdown: "종료 예약 취소",
  };
  if (needConfirm && !confirm(`PC에 '${labels[action] || action}' 명령을 실행할까요?`)) return;
  try {
    const res = await api("/api/pc/power", "POST", { action });
    showToast(res.message || `PC: ${labels[action] || action}`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function setPcVolume(level) {
  try {
    const res = await api("/api/pc/volume", "POST", { level: Number(level) });
    document.getElementById("pcVolSlider").value = res.volume;
    document.getElementById("pcVolVal").textContent = `${res.volume}%`;
    document.getElementById("pcMuteBtn").style.color = res.muted ? "var(--danger)" : "";
    document.getElementById("dashPcVolSlider").value = res.volume;
    document.getElementById("dashPcVolVal").textContent = `${res.volume}%`;
    const dashPcMute1 = document.getElementById("dashPcMuteBtn");
    dashPcMute1.textContent = res.muted ? "🔇" : "🔊";
    dashPcMute1.style.color = res.muted ? "var(--danger)" : "";
    showToast(`PC 볼륨 ${res.volume}%`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function pcVolumeAction(action) {
  try {
    const res = await api("/api/pc/volume", "POST", { action });
    document.getElementById("pcVolSlider").value = res.volume;
    document.getElementById("pcVolVal").textContent = `${res.volume}%`;
    document.getElementById("pcMuteBtn").style.color = res.muted ? "var(--danger)" : "";
    document.getElementById("dashPcVolSlider").value = res.volume;
    document.getElementById("dashPcVolVal").textContent = `${res.volume}%`;
    const dashPcMute2 = document.getElementById("dashPcMuteBtn");
    dashPcMute2.textContent = res.muted ? "🔇" : "🔊";
    dashPcMute2.style.color = res.muted ? "var(--danger)" : "";
    showToast(res.muted ? "PC 음소거됨" : `PC 볼륨 ${res.volume}%`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function pcMedia(action) {
  try {
    await api("/api/pc/media", "POST", { action });
    showToast(`PC 미디어: ${action}`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function openPcUrl() {
  const input = document.getElementById("pcUrlInput");
  const url = input.value.trim();
  if (!url) return;
  try {
    await api("/api/pc/url", "POST", { url });
    input.value = "";
    showToast("PC 브라우저에서 열었습니다");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function launchPcApp(preset, label) {
  try {
    await api("/api/pc/app", "POST", { preset });
    showToast(`PC 실행: ${label}`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendPcClipboard() {
  const input = document.getElementById("pcClipInput");
  const text = input.value;
  if (!text) return;
  try {
    const res = await api("/api/pc/clipboard", "POST", { text });
    input.value = "";
    showToast(`PC 클립보드에 복사됨 (${res.length}자)`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

// --- PC Mouse Touchpad & Keyboard ---
const pcActiveMods = new Set();
let pcTouchSens = Number(localStorage.getItem("myhome_pc_touch_sens") || 1.6);
if (!Number.isFinite(pcTouchSens) || pcTouchSens < 0.5 || pcTouchSens > 3.0) pcTouchSens = 1.6;

function updatePcTouchSens(val) {
  pcTouchSens = Number(val) || 1.6;
  localStorage.setItem("myhome_pc_touch_sens", String(pcTouchSens));
  const el = document.getElementById("pcTouchSensVal");
  if (el) el.textContent = `${pcTouchSens.toFixed(1)}x`;
}

function togglePcMod(mod, btn) {
  if (pcActiveMods.has(mod)) {
    pcActiveMods.delete(mod);
    btn.classList.remove("active");
  } else {
    pcActiveMods.add(mod);
    btn.classList.add("active");
  }
}

function clearPcMods() {
  pcActiveMods.clear();
  document.querySelectorAll(".mod-btn.active").forEach((b) => b.classList.remove("active"));
}

async function pcMouseClick(button = "left") {
  try {
    await api("/api/pc/mouse", "POST", { action: "click", button });
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function pcMouseDblClick() {
  try {
    await api("/api/pc/mouse", "POST", { action: "dblclick", button: "left" });
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function pcMouseScroll(delta) {
  try {
    await api("/api/pc/mouse", "POST", { action: "scroll", delta: Math.round(delta) });
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendPcKey(key) {
  const modifiers = Array.from(pcActiveMods);
  try {
    await api("/api/pc/key", "POST", { key, modifiers });
    if (modifiers.length) clearPcMods();
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendPcText(enter = false) {
  const input = document.getElementById("pcTypeInput");
  const text = input.value;
  if (!text && !enter) return;
  try {
    await api("/api/pc/text", "POST", { text, enter });
    input.value = "";
    showToast(enter ? "PC 텍스트 입력 + Enter" : `PC 텍스트 입력 (${text.length}자)`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

(function initPcTouchpad() {
  const pad = document.getElementById("pcTouchpad");
  if (!pad) return;
  const sensInput = document.getElementById("pcTouchSens");
  if (sensInput) {
    sensInput.value = String(pcTouchSens);
    updatePcTouchSens(pcTouchSens);
  }

  let pendingDx = 0;
  let pendingDy = 0;
  let pendingScroll = 0;
  let flushTimer = null;
  let inFlight = false;

  async function flushMove() {
    flushTimer = null;
    if (inFlight) {
      if (pendingDx || pendingDy || pendingScroll) {
        flushTimer = setTimeout(flushMove, 35);
      }
      return;
    }
    const dx = Math.round(pendingDx);
    const dy = Math.round(pendingDy);
    const scroll = Math.round(pendingScroll);
    pendingDx -= dx;
    pendingDy -= dy;
    pendingScroll -= scroll;
    if (!dx && !dy && !scroll) return;

    inFlight = true;
    try {
      if (scroll) {
        await api("/api/pc/mouse", "POST", { action: "scroll", delta: scroll });
      } else {
        await api("/api/pc/mouse", "POST", { action: "move", dx, dy });
      }
    } catch (_) {
      // Avoid toast spam during continuous drag
    } finally {
      inFlight = false;
      if (Math.abs(pendingDx) >= 1 || Math.abs(pendingDy) >= 1 || Math.abs(pendingScroll) >= 1) {
        flushTimer = setTimeout(flushMove, 35);
      }
    }
  }

  function scheduleFlush() {
    if (!flushTimer) flushTimer = setTimeout(flushMove, 35);
  }

  // Touch events (mobile: 1-finger move/tap/dbltap, 2-finger scroll/right-click)
  let tStartTime = 0;
  let tMoved = 0;
  let tLastX = 0;
  let tLastY = 0;
  let tMaxFingers = 0;
  let lastTapTime = 0;

  pad.addEventListener("touchstart", (e) => {
    e.preventDefault();
    pad.classList.add("active");
    tMaxFingers = Math.max(tMaxFingers, e.touches.length);
    if (e.touches.length === 1) {
      tStartTime = Date.now();
      tMoved = 0;
      tLastX = e.touches[0].clientX;
      tLastY = e.touches[0].clientY;
    } else if (e.touches.length >= 2) {
      tLastX = (e.touches[0].clientX + e.touches[1].clientX) / 2;
      tLastY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
    }
  }, { passive: false });

  pad.addEventListener("touchmove", (e) => {
    e.preventDefault();
    if (e.touches.length === 1 && tMaxFingers === 1) {
      const x = e.touches[0].clientX;
      const y = e.touches[0].clientY;
      const dx = x - tLastX;
      const dy = y - tLastY;
      tLastX = x;
      tLastY = y;
      tMoved += Math.hypot(dx, dy);
      pendingDx += dx * pcTouchSens;
      pendingDy += dy * pcTouchSens;
      scheduleFlush();
    } else if (e.touches.length >= 2) {
      const y = (e.touches[0].clientY + e.touches[1].clientY) / 2;
      const dy = y - tLastY;
      tLastY = y;
      tMoved += Math.abs(dy);
      pendingScroll += dy * 4.5;
      scheduleFlush();
    }
  }, { passive: false });

  pad.addEventListener("touchend", (e) => {
    e.preventDefault();
    if (e.touches.length > 0) return;
    pad.classList.remove("active");
    const elapsed = Date.now() - tStartTime;
    if (elapsed < 240 && tMoved < 10) {
      if (tMaxFingers >= 2) {
        pcMouseClick("right");
      } else {
        const now = Date.now();
        if (now - lastTapTime < 280) {
          lastTapTime = 0;
          pcMouseDblClick();
        } else {
          lastTapTime = now;
          pcMouseClick("left");
        }
      }
    }
    tMaxFingers = 0;
  }, { passive: false });

  // Mouse drag support for desktop browser testing
  let mDown = false;
  let mStart = 0;
  let mMoved = 0;
  let mLastX = 0;
  let mLastY = 0;

  pad.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    mDown = true;
    mStart = Date.now();
    mMoved = 0;
    mLastX = e.clientX;
    mLastY = e.clientY;
    pad.classList.add("active");
  });

  window.addEventListener("mousemove", (e) => {
    if (!mDown) return;
    const dx = e.clientX - mLastX;
    const dy = e.clientY - mLastY;
    mLastX = e.clientX;
    mLastY = e.clientY;
    mMoved += Math.hypot(dx, dy);
    pendingDx += dx * pcTouchSens;
    pendingDy += dy * pcTouchSens;
    scheduleFlush();
  });

  window.addEventListener("mouseup", () => {
    if (!mDown) return;
    mDown = false;
    pad.classList.remove("active");
    if (Date.now() - mStart < 220 && mMoved < 6) {
      pcMouseClick("left");
    }
  });

  pad.addEventListener("wheel", (e) => {
    e.preventDefault();
    pendingScroll += e.deltaY > 0 ? -120 : 120;
    scheduleFlush();
  }, { passive: false });
})();
