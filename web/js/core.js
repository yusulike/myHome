let toastTimer = null;
function showToast(msg, kind = "ok") {
  const el = document.getElementById("toast");
  document.getElementById("toastText").textContent = msg;
  el.className = "toast show" + (kind === "err" ? " err" : kind === "info" ? " info" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2300);
}

const dashOnlineState = { shield: false, nest: false, pc: false };

function updateDashSummary() {
  const count = Number(dashOnlineState.shield) + Number(dashOnlineState.nest) + Number(dashOnlineState.pc);
  const el = document.getElementById("dashOnlineSummary");
  if (el) el.textContent = `${count} / 3 기기 연결됨`;
}

function updateDashClock() {
  const el = document.getElementById("dashClock");
  if (!el) return;
  const now = new Date();
  el.textContent = now.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
}

function setView(view) {
  document.getElementById("shell").dataset.view = view;
  document.getElementById("viewDash").classList.toggle("active", view === "dashboard");
  document.getElementById("viewShield").classList.toggle("active", view === "shield");
  document.getElementById("viewNest").classList.toggle("active", view === "nest");
  document.getElementById("viewPc").classList.toggle("active", view === "pc");
  if (view === "shield") {
    const kodiPane = document.getElementById("tab-shield-kodi");
    if (kodiPane && kodiPane.classList.contains("active")) {
      refreshKodiStatus(true);
    }
  }
}

function switchTab(group, name, btn) {
  const groupEl = document.querySelector(`.tabs[data-tabgroup="${group}"]`);
  groupEl.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  const panel = groupEl.closest(".panel");
  panel.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
  document.getElementById(`tab-${group}-${name}`).classList.add("active");
  if (group === "shield" && name === "kodi") {
    refreshKodiStatus(true);
  }
}

const AUTH_TOKEN_STORAGE_KEY = "myhome_token";
let authModalOpen = false;

function getAuthToken() {
  try {
    return (localStorage.getItem(AUTH_TOKEN_STORAGE_KEY) || "").trim();
  } catch {
    return "";
  }
}

function setAuthToken(token) {
  const cleaned = String(token || "").trim();
  try {
    if (cleaned) {
      localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, cleaned);
    } else {
      localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors (e.g. private browsing restrictions)
  }
  updateAuthButtonState();
}

function updateAuthButtonState() {
  const btn = document.getElementById("topAuthBtn");
  const clearBtn = document.getElementById("authClearBtn");
  const hasToken = Boolean(getAuthToken());
  if (btn) {
    btn.classList.toggle("has-token", hasToken);
    btn.title = hasToken ? "인증 토큰 설정됨 (클릭하여 변경/초기화)" : "인증 토큰 설정";
  }
  if (clearBtn) {
    clearBtn.style.display = hasToken ? "" : "none";
  }
}

function openAuthModal(reason = "") {
  const modal = document.getElementById("authModal");
  if (!modal) return;
  const note = document.getElementById("authModalNote");
  const input = document.getElementById("authTokenInput");
  if (note) {
    if (reason) {
      note.textContent = reason;
      note.classList.add("err");
    } else if (!authModalOpen) {
      note.textContent = "서버에 MYHOME_TOKEN이 설정된 경우 인증 토큰을 입력하세요.";
      note.classList.remove("err");
    }
  }
  updateAuthButtonState();
  if (authModalOpen) return;
  authModalOpen = true;
  if (input) {
    input.value = getAuthToken();
  }
  modal.classList.add("show");
  modal.setAttribute("aria-hidden", "false");
  if (input) {
    setTimeout(() => {
      input.focus();
      input.select();
    }, 30);
  }
}

function closeAuthModal() {
  const modal = document.getElementById("authModal");
  authModalOpen = false;
  if (!modal) return;
  modal.classList.remove("show");
  modal.setAttribute("aria-hidden", "true");
}

function submitAuthToken(event) {
  if (event) event.preventDefault();
  const input = document.getElementById("authTokenInput");
  const note = document.getElementById("authModalNote");
  const token = input ? input.value.trim() : "";
  if (!token) {
    if (note) {
      note.textContent = "인증 토큰을 입력해 주세요.";
      note.classList.add("err");
    }
    if (input) input.focus();
    return;
  }
  setAuthToken(token);
  closeAuthModal();
  showToast("인증 토큰이 저장되었습니다");
  if (typeof refreshAll === "function") {
    refreshAll();
  }
}

function clearAuthToken() {
  setAuthToken("");
  const input = document.getElementById("authTokenInput");
  if (input) input.value = "";
  closeAuthModal();
  showToast("저장된 인증 토큰이 초기화되었습니다", "info");
  if (typeof refreshAll === "function") {
    refreshAll();
  }
}

function buildAuthHeaders(extraHeaders = {}) {
  const headers = { ...extraHeaders };
  const token = getAuthToken();
  if (token && !headers.Authorization && !headers.authorization) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

async function apiFetch(url, opts = {}) {
  const mergedOpts = {
    ...opts,
    headers: buildAuthHeaders(opts.headers || {}),
  };
  const res = await fetch(url, mergedOpts);
  if (res.status === 401) {
    const reason = getAuthToken()
      ? "인증 토큰이 올바르지 않습니다. 다시 입력해 주세요."
      : "이 서버는 인증 토큰이 필요합니다.";
    openAuthModal(reason);
  }
  return res;
}

async function api(url, method = "GET", body = null) {
  const opts = { method, headers: {} };
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await apiFetch(url, opts);
  const text = await res.text();
  let data = null;
  try {
    data = JSON.parse(text);
  } catch {
    if (res.status === 401) {
      throw new Error("인증이 필요합니다 (HTTP 401)");
    }
    throw new Error(
      res.status === 404
        ? `API(${url})를 찾을 수 없습니다. 웹 서버를 재시작해 주세요.`
        : `서버 응답 오류 (HTTP ${res.status})`
    );
  }
  if (res.status === 401) {
    throw new Error(data.error || "인증이 필요합니다 (HTTP 401)");
  }
  if (!res.ok) throw new Error(data.error || data.output || "요청 실패");
  return data;
}

updateAuthButtonState();
