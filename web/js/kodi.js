// --- Kodi JSON-RPC ---
const kodiState = {
  connected: false,
  playing: false,
  paused: false,
  totalSec: 0,
  subtitleEnabled: false,
  lastThumbUrl: "",
  pollInFlight: false,
  seekDragging: false,
  volDragging: false,
};

function formatKodiTime(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(r).padStart(2, "0");
  return h > 0 ? `${String(h).padStart(2, "0")}:${mm}:${ss}` : `${mm}:${ss}`;
}

function formatKodiTrack(t, fallback) {
  if (!t || typeof t !== "object") return fallback;
  const idx = t.index !== undefined && t.index !== null ? t.index : "";
  const name = (t.name || "").trim();
  const lang = (t.language || "").trim();
  if (name && lang && !name.toLowerCase().includes(lang.toLowerCase())) {
    return `${name} (${lang})`;
  }
  if (name) return name;
  if (lang) return `${lang} (#${Number(idx) + 1})`;
  return `${fallback} #${Number(idx) + 1}`;
}

function setKodiThumb(url) {
  const img = document.getElementById("kodiThumbImg");
  const ph = document.getElementById("kodiThumbPlaceholder");
  if (!img || !ph) return;
  if (!url) {
    kodiState.lastThumbUrl = "";
    img.style.display = "none";
    img.removeAttribute("src");
    ph.style.display = "";
    return;
  }
  if (kodiState.lastThumbUrl === url && img.style.display === "block") return;
  kodiState.lastThumbUrl = url;
  img.onload = () => {
    img.style.display = "block";
    ph.style.display = "none";
  };
  img.onerror = () => {
    img.style.display = "none";
    ph.style.display = "";
  };
  img.src = url;
}

function renderKodiStatus(data) {
  const badge = document.getElementById("kodiBadge");
  const verText = document.getElementById("kodiVerText");
  const errNote = document.getElementById("kodiErrNote");
  const hostIn = document.getElementById("kodiHostInput");
  const portIn = document.getElementById("kodiPortInput");
  const userIn = document.getElementById("kodiUserInput");
  const passIn = document.getElementById("kodiPassInput");
  const dashRow = document.getElementById("dashShieldKodiRow");
  const dashTitle = document.getElementById("dashShieldKodi");

  if (data.host && !hostIn.value) hostIn.value = data.host;
  if (data.port && !portIn.value) portIn.value = data.port;
  if (data.user && !userIn.value) userIn.value = data.user;
  if (passIn) {
    passIn.placeholder = data.has_password
      ? "비밀번호 설정됨 (변경 시 입력)"
      : "Password (미설정 시 비움)";
  }

  kodiState.connected = Boolean(data.connected);
  kodiState.playing = Boolean(data.playing);
  kodiState.paused = Boolean(data.paused);
  kodiState.totalSec = Number(data.total_sec) || 0;
  kodiState.subtitleEnabled = Boolean(data.subtitle_enabled);

  badge.className = "badge";
  if (!data.connected) {
    badge.classList.add("offline");
    badge.textContent = "Kodi 미연결";
    verText.textContent = data.host ? `${data.host}:${data.port || 8080}` : "";
    if (data.error) {
      errNote.style.display = "block";
      errNote.textContent = `연결 대기: ${data.error}`;
    } else {
      errNote.style.display = "none";
    }
    setKodiThumb("");
    document.getElementById("kodiNowTitle").textContent = "Kodi에 연결되지 않음";
    document.getElementById("kodiNowSub").textContent = "Kodi 실행 및 HTTP 원격 제어 설정을 확인하세요.";
    const seek = document.getElementById("kodiSeekSlider");
    seek.disabled = true;
    if (!kodiState.seekDragging) seek.value = 0;
    document.getElementById("kodiTimeCur").textContent = "00:00";
    document.getElementById("kodiTimeTotal").textContent = "00:00";
    document.getElementById("kodiPlayPauseBtn").textContent = "재생";
    if (dashRow) dashRow.style.display = "none";
    return;
  }

  badge.classList.add("online");
  badge.textContent = "Kodi 연결됨";
  verText.textContent = data.version ? `v${data.version}` : "";
  errNote.style.display = "none";

  // Volume
  const volSlider = document.getElementById("kodiVolSlider");
  const volVal = document.getElementById("kodiVolVal");
  const muteBtn = document.getElementById("kodiMuteBtn");
  if (data.volume !== null && data.volume !== undefined) {
    if (!kodiState.volDragging) {
      volSlider.value = data.volume;
      volVal.textContent = `${data.volume}%`;
    }
  } else {
    volVal.textContent = "-";
  }
  muteBtn.style.color = data.muted ? "var(--danger)" : "";

  // Now Playing
  const active = Boolean(data.playing || data.paused);
  const item = data.item || {};
  const titleEl = document.getElementById("kodiNowTitle");
  const subEl = document.getElementById("kodiNowSub");
  const playBtn = document.getElementById("kodiPlayPauseBtn");
  const seek = document.getElementById("kodiSeekSlider");

  if (active) {
    const displayTitle = item.title || item.label || "재생 중";
    const parts = [];
    if (item.showtitle) parts.push(item.showtitle);
    if (Number(item.season) >= 0 && Number(item.episode) >= 0) {
      const s = String(item.season).padStart(2, "0");
      const e = String(item.episode).padStart(2, "0");
      parts.push(`S${s}E${e}`);
    }
    parts.push(data.paused ? "일시정지" : "재생 중");
    if (data.player_type) parts.push(data.player_type);

    titleEl.textContent = displayTitle;
    titleEl.title = displayTitle;
    subEl.textContent = parts.join(" · ");
    setKodiThumb(item.thumb_url || "");

    playBtn.textContent = data.paused ? "재생" : "일시정지";
    seek.disabled = data.can_seek === false;
    if (!kodiState.seekDragging) {
      const pct = Number(data.percentage);
      seek.value = Number.isFinite(pct) ? Math.min(100, Math.max(0, pct)) : 0;
      document.getElementById("kodiTimeCur").textContent = formatKodiTime(data.time_sec);
    }
    document.getElementById("kodiTimeTotal").textContent = formatKodiTime(data.total_sec);

    if (dashRow && dashTitle) {
      const prefix = data.paused ? "⏸ " : "▶ ";
      dashTitle.textContent = prefix + displayTitle;
      dashTitle.title = displayTitle;
      dashRow.style.display = "flex";
    }
  } else {
    titleEl.textContent = "재생 중인 미디어 없음";
    titleEl.title = "";
    subEl.textContent = "Kodi 대기 중 · 아래에서 URL, 애드온, 채널을 바로 열 수 있습니다.";
    setKodiThumb("");
    playBtn.textContent = "재생";
    seek.disabled = true;
    if (!kodiState.seekDragging) seek.value = 0;
    document.getElementById("kodiTimeCur").textContent = "00:00";
    document.getElementById("kodiTimeTotal").textContent = "00:00";
    if (dashRow) dashRow.style.display = "none";
  }

  // Subtitles
  const subToggle = document.getElementById("kodiSubToggleBtn");
  subToggle.textContent = data.subtitle_enabled ? "자막 On" : "자막 Off";
  subToggle.classList.toggle("kodi-sub-on", Boolean(data.subtitle_enabled));

  const subSel = document.getElementById("kodiSubSelect");
  const subs = Array.isArray(data.subtitles) ? data.subtitles : [];
  const curSubIdx = data.current_subtitle && data.current_subtitle.index !== undefined
    ? String(data.current_subtitle.index)
    : "";
  if (document.activeElement !== subSel) {
    subSel.innerHTML = "";
    if (!subs.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "자막 없음";
      subSel.appendChild(opt);
      subSel.disabled = true;
    } else {
      subSel.disabled = false;
      for (const s of subs) {
        const opt = document.createElement("option");
        opt.value = String(s.index);
        opt.textContent = formatKodiTrack(s, "자막");
        subSel.appendChild(opt);
      }
      if (curSubIdx !== "") subSel.value = curSubIdx;
    }
  }

  // Audio streams
  const audSel = document.getElementById("kodiAudioSelect");
  const auds = Array.isArray(data.audio_streams) ? data.audio_streams : [];
  const curAudIdx = data.current_audio && data.current_audio.index !== undefined
    ? String(data.current_audio.index)
    : "";
  if (document.activeElement !== audSel) {
    audSel.innerHTML = "";
    if (!auds.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "트랙 없음";
      audSel.appendChild(opt);
      audSel.disabled = true;
    } else {
      audSel.disabled = false;
      for (const a of auds) {
        const opt = document.createElement("option");
        opt.value = String(a.index);
        opt.textContent = formatKodiTrack(a, "오디오");
        audSel.appendChild(opt);
      }
      if (curAudIdx !== "") audSel.value = curAudIdx;
    }
  }
}

async function refreshKodiStatus(silent = true) {
  if (kodiState.pollInFlight) return;
  kodiState.pollInFlight = true;
  try {
    const data = await api("/api/kodi/status");
    renderKodiStatus(data);
    if (!silent) {
      showToast(data.connected ? "Kodi 상태 갱신됨" : "Kodi 미연결 상태", data.connected ? "info" : "err");
    }
  } catch (err) {
    kodiState.connected = false;
    kodiState.playing = false;
    const badge = document.getElementById("kodiBadge");
    if (badge) {
      badge.className = "badge offline";
      badge.textContent = "Kodi 오류";
    }
    const dashRow = document.getElementById("dashShieldKodiRow");
    if (dashRow) dashRow.style.display = "none";
    if (!silent) showToast(err.message, "err");
  } finally {
    kodiState.pollInFlight = false;
  }
}

function onKodiSeekInput(val) {
  if (kodiState.totalSec > 0) {
    const targetSec = (Number(val) / 100) * kodiState.totalSec;
    document.getElementById("kodiTimeCur").textContent = formatKodiTime(targetSec);
  }
}

async function kodiSeekPercentage(val) {
  kodiState.seekDragging = false;
  const pct = Number(val);
  if (!Number.isFinite(pct)) return;
  try {
    await api("/api/kodi/player", "POST", { action: "seek", percentage: pct });
    setTimeout(() => refreshKodiStatus(true), 350);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function kodiPlayerAction(action, extra = {}) {
  try {
    await api("/api/kodi/player", "POST", { action, ...extra });
    setTimeout(() => refreshKodiStatus(true), 350);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function setKodiVolume(level) {
  kodiState.volDragging = false;
  try {
    await api("/api/kodi/volume", "POST", { level: Number(level) });
    showToast(`Kodi 볼륨 ${level}%`, "info");
    setTimeout(() => refreshKodiStatus(true), 250);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function kodiVolumeMute() {
  try {
    await api("/api/kodi/volume", "POST", { action: "mute" });
    setTimeout(() => refreshKodiStatus(true), 250);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function toggleKodiSubtitle() {
  const nextAction = kodiState.subtitleEnabled ? "off" : "on";
  try {
    await api("/api/kodi/subtitle", "POST", { action: nextAction });
    showToast(nextAction === "on" ? "자막 켜짐" : "자막 꺼짐", "info");
    setTimeout(() => refreshKodiStatus(true), 300);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function selectKodiSubtitle(val) {
  if (val === "") return;
  try {
    await api("/api/kodi/subtitle", "POST", { index: Number(val), enable: true });
    showToast("자막 트랙 변경됨", "info");
    setTimeout(() => refreshKodiStatus(true), 300);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function selectKodiAudio(val) {
  if (val === "") return;
  try {
    await api("/api/kodi/audio", "POST", { index: Number(val) });
    showToast("오디오 트랙 변경됨", "info");
    setTimeout(() => refreshKodiStatus(true), 300);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function nextKodiAudio() {
  try {
    await api("/api/kodi/audio", "POST", { action: "next" });
    showToast("다음 오디오 트랙으로 전환", "info");
    setTimeout(() => refreshKodiStatus(true), 300);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendKodiText() {
  const input = document.getElementById("kodiTextInput");
  const text = input.value;
  if (!text) return;
  try {
    await api("/api/kodi/text", "POST", { text, done: true });
    input.value = "";
    showToast("Kodi로 텍스트 전송 완료");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function sendKodiNotify(customTitle, customMsg, customImg) {
  const titleInput = document.getElementById("kodiNotifyTitle");
  const msgInput = document.getElementById("kodiNotifyMsg");
  const imgInput = document.getElementById("kodiNotifyImage");
  const title = (customTitle !== undefined ? customTitle : titleInput.value).trim() || "myHome";
  const message = (customMsg !== undefined ? customMsg : msgInput.value).trim();
  const image = customImg || imgInput.value || "info";
  if (!message) {
    showToast("알림 메시지를 입력하세요", "err");
    msgInput.focus();
    return;
  }
  try {
    await api("/api/kodi/notify", "POST", { title, message, displaytime: 5000, image });
    if (customMsg === undefined) msgInput.value = "";
    showToast("TV 화면 알림 전송 완료");
  } catch (err) {
    showToast(err.message, "err");
  }
}

function quickKodiNotify(title, message, image = "info") {
  sendKodiNotify(title, message, image);
}

async function openKodiUrl() {
  const input = document.getElementById("kodiOpenUrl");
  const url = input.value.trim();
  if (!url) return;
  showToast("Kodi에서 스트림 여는 중...", "info");
  try {
    await api("/api/kodi/open", "POST", { url });
    input.value = "";
    showToast("Kodi 재생 요청 완료");
    setTimeout(() => refreshKodiStatus(true), 1000);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function openKodiAddon(addonId, label) {
  try {
    await api("/api/kodi/open", "POST", { addon_id: addonId });
    showToast(`${label || addonId} 실행 요청`);
    setTimeout(() => refreshKodiStatus(true), 1000);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function loadKodiChannels() {
  const container = document.getElementById("kodiChannelsList");
  showToast("실시간 TV 채널 불러오는 중...", "info");
  try {
    const res = await api("/api/kodi/channels");
    const channels = Array.isArray(res.channels) ? res.channels : [];
    container.innerHTML = "";
    if (!channels.length) {
      const empty = document.createElement("div");
      empty.className = "kodi-empty";
      empty.textContent = "표시할 PVR / 실시간 TV 채널이 없습니다.";
      container.appendChild(empty);
      showToast("채널 목록이 비어 있습니다", "info");
      return;
    }
    for (const ch of channels) {
      const btn = document.createElement("button");
      btn.className = "kodi-ch-btn";
      btn.onclick = () => openKodiChannel(ch.channelid, ch.label);

      const top = document.createElement("div");
      top.className = "kodi-ch-top";
      if (ch.channelnumber !== undefined && ch.channelnumber !== null) {
        const num = document.createElement("span");
        num.className = "kodi-ch-num";
        num.textContent = String(ch.channelnumber);
        top.appendChild(num);
      }
      const name = document.createElement("span");
      name.className = "kodi-ch-name";
      name.textContent = ch.label || `채널 ${ch.channelid}`;
      top.appendChild(name);
      btn.appendChild(top);

      const progTitle = ch.broadcastnow && ch.broadcastnow.title ? ch.broadcastnow.title : "";
      if (progTitle) {
        const prog = document.createElement("div");
        prog.className = "kodi-ch-prog";
        prog.textContent = progTitle;
        prog.title = progTitle;
        btn.appendChild(prog);
      }
      container.appendChild(btn);
    }
    showToast(`${channels.length}개 채널 불러옴`);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function openKodiChannel(channelId, label) {
  try {
    await api("/api/kodi/open", "POST", { channel_id: channelId });
    showToast(`채널 전환: ${label || channelId}`);
    setTimeout(() => refreshKodiStatus(true), 1000);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function saveKodiConfig() {
  const host = document.getElementById("kodiHostInput").value.trim();
  const port = Number(document.getElementById("kodiPortInput").value || 8080);
  const user = document.getElementById("kodiUserInput").value.trim();
  const password = document.getElementById("kodiPassInput").value;
  showToast("Kodi 연결 설정 저장 중...", "info");
  try {
    const data = await api("/api/kodi/config", "POST", { host, port, user, password });
    document.getElementById("kodiPassInput").value = "";
    if (data && typeof data.connected === "boolean") {
      renderKodiStatus(data);
      showToast(data.connected ? "Kodi 연결 완료" : "설정 저장됨 (Kodi 미연결)", data.connected ? "ok" : "info");
    } else {
      await refreshKodiStatus(false);
    }
  } catch (err) {
    showToast(err.message, "err");
  }
}

(function initKodiSliders() {
  const seek = document.getElementById("kodiSeekSlider");
  if (seek) {
    ["pointerdown", "mousedown", "touchstart"].forEach((ev) =>
      seek.addEventListener(ev, () => { kodiState.seekDragging = true; })
    );
    ["pointerup", "mouseup", "touchend", "pointercancel"].forEach((ev) =>
      seek.addEventListener(ev, () => { kodiState.seekDragging = false; })
    );
  }
  const vol = document.getElementById("kodiVolSlider");
  if (vol) {
    ["pointerdown", "mousedown", "touchstart"].forEach((ev) =>
      vol.addEventListener(ev, () => { kodiState.volDragging = true; })
    );
    ["pointerup", "mouseup", "touchend", "pointercancel"].forEach((ev) =>
      vol.addEventListener(ev, () => { kodiState.volDragging = false; })
    );
  }
})();

function shouldPollKodi() {
  if (document.visibilityState !== "visible") return false;
  const shell = document.getElementById("shell");
  const kodiPane = document.getElementById("tab-shield-kodi");
  const onKodiTab = shell && shell.dataset.view === "shield" && kodiPane && kodiPane.classList.contains("active");
  return Boolean(onKodiTab || kodiState.playing);
}
