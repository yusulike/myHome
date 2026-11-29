// --- Google Nest Hub ---
function renderNestStatus(data) {
  const badge = document.getElementById("nestBadge");
  const topPill = document.getElementById("topNestPill");
  const topState = document.getElementById("topNestState");
  const hostInput = document.getElementById("nestHostInput");
  const slider = document.getElementById("nestVolSlider");
  const volVal = document.getElementById("nestVolVal");
  const muteBtn = document.getElementById("nestMuteBtn");
  const errNote = document.getElementById("nestErrNote");

  if (data.host && !hostInput.value) hostInput.value = data.host;

  badge.className = "badge";
  topPill.className = "pill";

  if (!data.available) {
    badge.classList.add("offline");
    badge.textContent = "모듈 없음";
    topPill.classList.add("offline");
    topState.textContent = "모듈 없음";
    return;
  }

  if (data.connected) {
    badge.classList.add("nest-on");
    badge.textContent = "연결됨";
    topPill.classList.add("nest-online");
    topState.textContent = data.volume !== null && data.volume !== undefined ? `${data.volume}%` : "연결됨";
  } else {
    badge.classList.add("offline");
    badge.textContent = "오프라인";
    topPill.classList.add("offline");
    topState.textContent = "오프라인";
  }

  if (data.volume !== null && data.volume !== undefined) {
    slider.value = data.volume;
    volVal.textContent = `${data.volume}%`;
  } else {
    volVal.textContent = "-";
  }
  muteBtn.style.color = data.muted ? "var(--danger)" : "";

  const devLabel = `${data.name || "Nest"} · ${data.host || "미설정"}`;
  const appLabel = `${data.app_name || "-"} (${data.media_state || "IDLE"})`;
  const mediaLabel = data.media_title
    ? `${data.media_title}${data.media_artist ? " - " + data.media_artist : ""}`
    : "-";

  document.getElementById("nestInfoDevice").textContent = devLabel;
  document.getElementById("nestInfoApp").textContent = appLabel;
  document.getElementById("nestInfoMedia").textContent = mediaLabel;
  document.getElementById("nestInfoMedia").title = mediaLabel;

  const dashNestBadge = document.getElementById("dashNestBadge");
  dashNestBadge.className = badge.className;
  dashNestBadge.textContent = badge.textContent;
  document.getElementById("dashNestDevice").textContent = devLabel;
  document.getElementById("dashNestApp").textContent = appLabel;
  document.getElementById("dashNestMedia").textContent = mediaLabel;
  document.getElementById("dashNestMedia").title = mediaLabel;
  if (data.volume !== null && data.volume !== undefined) {
    document.getElementById("dashNestVolSlider").value = data.volume;
    document.getElementById("dashNestVolVal").textContent = `${data.volume}%`;
  } else {
    document.getElementById("dashNestVolVal").textContent = "-";
  }
  const dashNestMute = document.getElementById("dashNestMuteBtn");
  dashNestMute.textContent = data.muted ? "🔇" : "🔊";
  dashNestMute.style.color = data.muted ? "var(--danger)" : "";
  dashOnlineState.nest = Boolean(data.connected);
  updateDashSummary();

  if (data.error) {
    errNote.style.display = "block";
    errNote.textContent = data.error;
  } else {
    errNote.style.display = "none";
  }
}

async function refreshNestStatus() {
  try {
    const data = await api("/api/nest/status");
    renderNestStatus(data);
  } catch (err) {
    document.getElementById("nestBadge").className = "badge offline";
    document.getElementById("nestBadge").textContent = "오류";
    document.getElementById("nestErrNote").style.display = "block";
    document.getElementById("nestErrNote").textContent = err.message;
  }
}

async function discoverNest() {
  showToast("LAN에서 Cast 기기 탐색 중...", "info");
  try {
    const res = await api("/api/nest/discover");
    const sel = document.getElementById("nestSelect");
    sel.innerHTML = `<option value="">탐색된 기기 (${res.devices.length})</option>`;
    for (const d of res.devices) {
      const opt = document.createElement("option");
      opt.value = JSON.stringify({ host: d.host, port: d.port, name: d.name });
      opt.textContent = `${d.name} (${d.host})`;
      sel.appendChild(opt);
    }
    showToast(`${res.devices.length}대 기기 발견`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function onSelectNestDevice() {
  const val = document.getElementById("nestSelect").value;
  if (!val) return;
  const dev = JSON.parse(val);
  document.getElementById("nestHostInput").value = dev.host;
  connectNest(dev.host, dev.port, dev.name);
}

async function connectNest(hostArg, portArg, nameArg) {
  const host = (hostArg || document.getElementById("nestHostInput").value).trim();
  if (!host) {
    showToast("Nest IP를 입력하거나 탐색에서 선택하세요", "err");
    return;
  }
  showToast("Nest 연결 중...", "info");
  try {
    const data = await api("/api/nest/connect", "POST", {
      host,
      port: portArg || 8009,
      name: nameArg || "",
    });
    renderNestStatus(data);
    showToast(`Nest 연결됨: ${data.name || host}`);
  } catch (err) {
    showToast(err.message, "err");
    refreshNestStatus();
  }
}

async function setNestVolume(level) {
  try {
    const data = await api("/api/nest/volume", "POST", { level: Number(level) });
    renderNestStatus(data);
    showToast(`Nest 볼륨 ${data.volume}%`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function nestVolumeAction(action) {
  try {
    const data = await api("/api/nest/volume", "POST", { action });
    renderNestStatus(data);
    showToast(data.muted ? "Nest 음소거됨" : `Nest 볼륨 ${data.volume}%`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function nestMedia(action) {
  try {
    const data = await api("/api/nest/media", "POST", { action });
    renderNestStatus(data);
    showToast(`Nest 미디어: ${action}`, "info");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendNestTts(customText) {
  const input = document.getElementById("nestTtsInput");
  const text = (customText !== undefined ? customText : input.value).trim();
  const lang = document.getElementById("nestTtsLang").value;
  if (!text) return;
  showToast("음성 생성 및 전송 중...", "info");
  try {
    await api("/api/nest/tts", "POST", { text, lang });
    if (customText === undefined) input.value = "";
    showToast("TTS 방송 전송 완료");
    setTimeout(refreshNestStatus, 1000);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function quickTts(msg) { sendNestTts(msg); }

async function playNestUrl() {
  const url = document.getElementById("nestUrlInput").value.trim();
  if (!url) return;
  showToast("미디어 URL 전송 중...", "info");
  try {
    await api("/api/nest/play", "POST", { url });
    showToast("재생 요청 완료");
    setTimeout(refreshNestStatus, 1200);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function uploadNestMedia(droppedFile) {
  const fileInput = document.getElementById("nestFileInput");
  const file = droppedFile || (fileInput.files && fileInput.files[0]);
  if (!file) {
    showToast("전송할 파일을 선택하세요", "err");
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    showToast("파일 크기는 최대 20MB까지 지원합니다", "err");
    return;
  }
  showToast(`전송 중: ${file.name}`, "info");
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      await api("/api/nest/upload", "POST", {
        filename: file.name,
        content_type: file.type || "",
        data_base64: reader.result,
      });
      showToast(`화면 전송 완료: ${file.name}`);
      setTimeout(refreshNestStatus, 1200);
    } catch (err) {
      showToast(err.message, "err");
    }
  };
  reader.onerror = () => showToast("파일 읽기에 실패했습니다", "err");
  reader.readAsDataURL(file);
}

async function showNestBoard() {
  const title = document.getElementById("nestBoardTitle").value.trim() || "알림";
  const message = document.getElementById("nestBoardMsg").value.trim();
  const theme = document.getElementById("nestBoardTheme").value;
  if (!message) {
    showToast("화면에 표시할 문구를 입력하세요", "err");
    return;
  }
  showToast("액정 알림판 전송 중...", "info");
  try {
    await api("/api/nest/board", "POST", { title, message, theme });
    showToast("알림판 표시 완료");
    setTimeout(refreshNestStatus, 1200);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function quickBoard(title, message, theme) {
  document.getElementById("nestBoardTitle").value = title;
  document.getElementById("nestBoardMsg").value = message;
  document.getElementById("nestBoardTheme").value = theme;
  showNestBoard();
}

async function castNestWeb() {
  const url = document.getElementById("nestWebUrl").value.trim();
  if (!url) return;
  showToast("웹 페이지 전송 중...", "info");
  try {
    await api("/api/nest/web", "POST", { url, force: true });
    showToast("웹 페이지 표시 요청 완료");
    setTimeout(refreshNestStatus, 1500);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function playNestYoutube() {
  const url = document.getElementById("nestYtInput").value.trim();
  if (!url) return;
  showToast("YouTube 영상 실행 중...", "info");
  try {
    const res = await api("/api/nest/youtube", "POST", { url });
    showToast(`YouTube 실행: ${res.video_id}`);
    setTimeout(refreshNestStatus, 1500);
  } catch (err) {
    showToast(err.message, "err");
  }
}

// Drag & Drop for Nest Upload
(function initNestDropzone() {
  const dz = document.getElementById("nestDropzone");
  if (!dz) return;
  ["dragenter", "dragover"].forEach((ev) =>
    dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("dragover"); })
  );
  ["dragleave", "drop"].forEach((ev) =>
    dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("dragover"); })
  );
  dz.addEventListener("drop", (e) => {
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) uploadNestMedia(file);
  });
})();
