/* =========================================================================
   AIoT HUTECH - Cloud Dashboard (Tuần 5)
   Kết nối REST + WebSocket tới FastAPI Gateway; dữ liệu thật đi qua MQTT Cloud.
   ========================================================================= */

const $ = (id) => document.getElementById(id);

const nf1 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf0 = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 });

const ui = {
  latest: null,
  devices: { led: "OFF", relay: "OFF" },
  node: { node_id: "--", online: false, ip: null, rssi: null, fw: null },
  history: [],
  logs: [],
  pending: new Map(), // device -> {requestId, timer}
  mqttConnected: false,
  ws: null,
  wsConnected: false,
  reconnectTimer: null,
  lastAck: null,
  broker: "broker.hivemq.com:8883",
  topics: {},
  monitoringConfig: { mode: "normal", interval_s: 5, temp_max: 35, hum_max: 80, lux_min: 50 },
  voiceInputMode: "text",
  dbCount: 0,
};

let envChart = null;
let lightChart = null;

/* ------------------------------- Charts ------------------------------- */
function initCharts() {
  if (typeof Chart === "undefined") {
    console.warn("Chart.js chưa được nạp");
    return;
  }

  Chart.defaults.color = "#64748b";
  Chart.defaults.font.family = "'Inter', 'Segoe UI', system-ui, sans-serif";
  Chart.defaults.font.size = 11;

  const envCtx = $("envChart").getContext("2d");
  const tempFill = envCtx.createLinearGradient(0, 0, 0, 240);
  tempFill.addColorStop(0, "rgba(217, 91, 108, 0.28)");
  tempFill.addColorStop(1, "rgba(217, 91, 108, 0.02)");
  const humFill = envCtx.createLinearGradient(0, 0, 0, 240);
  humFill.addColorStop(0, "rgba(37, 137, 216, 0.14)");
  humFill.addColorStop(1, "rgba(37, 137, 216, 0)");

  envChart = new Chart(envCtx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "Nhiệt độ (°C)",
          data: [],
          borderColor: "#d95b6c",
          backgroundColor: tempFill,
          borderWidth: 2,
          pointRadius: 2,
          pointBackgroundColor: "#d95b6c",
          pointHoverRadius: 4,
          tension: 0.35,
          fill: true,
          yAxisID: "y",
        },
        {
          label: "Độ ẩm (%)",
          data: [],
          borderColor: "#2589d8",
          backgroundColor: humFill,
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 4,
          tension: 0.35,
          fill: true,
          yAxisID: "y1",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 350 },
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "#ffffff",
          borderColor: "#e2e8f0",
          borderWidth: 1,
          titleColor: "#182034",
          bodyColor: "#475569",
          padding: 10,
          cornerRadius: 8,
          displayColors: true,
        },
      },
      scales: {
        x: {
          grid: { display: false },
          border: { color: "#e5e9f2" },
          ticks: { maxTicksLimit: 7, maxRotation: 0, color: "#64748b", font: { size: 11 } },
        },
        y: {
          position: "left",
          min: 20,
          max: 40,
          grid: { color: "#edf1f7" },
          border: { display: false },
          ticks: { color: "#64748b", font: { size: 11 }, callback: (v) => `${v}°` },
        },
        y1: {
          position: "right",
          min: 30,
          max: 100,
          grid: { display: false },
          border: { display: false },
          ticks: { color: "#64748b", font: { size: 11 }, callback: (v) => `${v}%` },
        },
      },
    },
  });

  const lightCtx = $("lightChart").getContext("2d");
  const lightGrad = lightCtx.createLinearGradient(0, 0, 0, 210);
  lightGrad.addColorStop(0, "#38bdf8");
  lightGrad.addColorStop(1, "#0284c7");

  lightChart = new Chart(lightCtx, {
    type: "bar",
    data: {
      labels: [],
      datasets: [
        {
          label: "Ánh sáng (lux)",
          data: [],
          backgroundColor: lightGrad,
          hoverBackgroundColor: "#0ea5e9",
          borderRadius: 6,
          borderSkipped: false,
          barPercentage: 0.56,
          categoryPercentage: 0.78,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 300 },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "#ffffff",
          borderColor: "#e2e8f0",
          borderWidth: 1,
          titleColor: "#182034",
          bodyColor: "#0284c7",
          padding: 9,
          cornerRadius: 8,
        },
      },
      scales: {
        x: {
          grid: { display: false },
          border: { color: "#e5e9f2" },
          ticks: { maxTicksLimit: 8, maxRotation: 0, color: "#64748b", font: { size: 11 } },
        },
        y: {
          beginAtZero: true,
          suggestedMax: 400,
          grid: { color: "#edf1f7" },
          border: { display: false },
          ticks: { color: "#64748b", font: { size: 11 }, callback: (v) => `${v}` },
        },
      },
    },
  });
}

/* ------------------------------- Helpers ------------------------------- */
function fmtTime(value) {
  if (!value) return "--:--:--";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "--:--:--";
  return d.toLocaleTimeString("vi-VN", { hour12: false });
}

function labelFromRow(row) {
  return fmtTime(row.ts || row.server_ts);
}

function setHistory(rows) {
  ui.history = (rows || []).slice(-50).map((r) => ({
    label: labelFromRow(r),
    temp: Number(r.temperature),
    hum: Number(r.humidity),
    light: Number(r.light),
    ts: r.ts || r.server_ts,
  }));
  redrawCharts();
}

function pushPoint(data) {
  const point = {
    label: fmtTime(data.server_ts || new Date().toISOString()),
    temp: Number(data.temperature),
    hum: Number(data.humidity),
    light: Number(data.light),
    ts: data.server_ts,
  };
  const last = ui.history[ui.history.length - 1];
  if (
    last &&
    last.label === point.label &&
    last.temp === point.temp &&
    last.hum === point.hum &&
    last.light === point.light
  ) {
    return;
  }
  ui.history.push(point);
  if (ui.history.length > 50) ui.history.shift();
  redrawCharts();
}

function redrawCharts() {
  if (!envChart || !lightChart) return;
  const labels = ui.history.map((p) => p.label);
  envChart.data.labels = labels;
  envChart.data.datasets[0].data = ui.history.map((p) => p.temp);
  envChart.data.datasets[1].data = ui.history.map((p) => p.hum);
  envChart.update("none");

  const barSlice = ui.history.slice(-18);
  lightChart.data.labels = barSlice.map((p) => p.label);
  lightChart.data.datasets[0].data = barSlice.map((p) => p.light);
  lightChart.update("none");

  const temps = ui.history.map((p) => p.temp).filter(Number.isFinite);
  const hums = ui.history.map((p) => p.hum).filter(Number.isFinite);
  if ($("avgTempStat") && temps.length) {
    const avgT = temps.reduce((a, b) => a + b, 0) / temps.length;
    $("avgTempStat").textContent = `${nf1.format(avgT)} °C`;
  }
  if ($("avgHumStat") && hums.length) {
    const avgH = hums.reduce((a, b) => a + b, 0) / hums.length;
    $("avgHumStat").textContent = `${nf1.format(avgH)} %`;
  }
}

function delta(key) {
  if (ui.history.length < 2) return "";
  const a = ui.history[ui.history.length - 2][key];
  const b = ui.history[ui.history.length - 1][key];
  if (!Number.isFinite(a) || !Number.isFinite(b)) return "";
  const d = b - a;
  if (Math.abs(d) < 0.05) return "±0";
  return `${d > 0 ? "+" : ""}${nf1.format(d)}`;
}

function clampPct(value, min, max) {
  const pct = ((value - min) / (max - min)) * 100;
  return Math.max(2, Math.min(100, pct));
}

function updateComfortGauge(temp, hum, light) {
  let score = 100;
  if (Number.isFinite(temp)) {
    if (temp < 24) score -= Math.min(35, (24 - temp) * 5);
    else if (temp > 28) score -= Math.min(40, (temp - 28) * 6);
  }
  if (Number.isFinite(hum)) {
    if (hum < 40) score -= Math.min(25, (40 - hum) * 1.2);
    else if (hum > 65) score -= Math.min(35, (hum - 65) * 1.5);
  }
  if (Number.isFinite(light) && light < 200) {
    score -= Math.min(18, ((200 - light) / 200) * 18);
  }
  score = Math.max(0, Math.min(100, Math.round(score)));

  if ($("comfortScore")) $("comfortScore").textContent = String(score);
  const needle = $("comfortNeedle");
  if (needle) {
    const deg = (score / 100) * 180 - 90;
    needle.style.transform = `rotate(${deg.toFixed(1)}deg)`;
  }
  const statusEl = $("comfortStatus");
  if (statusEl) {
    if (score >= 78) statusEl.textContent = "Môi trường rất dễ chịu";
    else if (score >= 55) statusEl.textContent = "Ổn định, đủ sáng sinh hoạt";
    else statusEl.textContent = "Cần điều chỉnh thông gió hoặc ánh sáng";
  }
}

/* ------------------------------- Render ------------------------------- */
function renderMetrics() {
  const online = !!ui.node?.online;
  const d = ui.latest;
  if (!online || !d) {
    const subMsg = !online ? "Mạch cảm biến ngoại tuyến" : "Chưa có dữ liệu";
    $("tempValue").textContent = "--";
    $("humValue").textContent = "--";
    $("lightValue").textContent = "--";
    if ($("lightNow")) $("lightNow").textContent = "--";
    $("tempTrend").textContent = "";
    $("humTrend").textContent = "";
    $("lightTrend").textContent = "";
    $("tempSub").textContent = subMsg;
    $("humSub").textContent = subMsg;
    $("lightSub").textContent = subMsg;
    if ($("comfortScore")) $("comfortScore").textContent = "--";
    if ($("comfortNeedle")) $("comfortNeedle").style.transform = "rotate(-90deg)";
    if ($("comfortStatus")) {
      $("comfortStatus").textContent = !online
        ? "Mạch cảm biến đang ngoại tuyến"
        : "Đang chờ dữ liệu cảm biến";
    }
    const banner = $("alertBanner");
    if (banner) banner.hidden = true;
    return;
  }

  const temp = Number(d.temperature);
  const hum = Number(d.humidity);
  const light = Number(d.light);
  const time = fmtTime(d.server_ts);

  if (Number.isFinite(temp)) {
    $("tempValue").textContent = nf1.format(temp);
    $("tempSub").textContent = `DHT22 · ${time}`;
    $("tempTrend").textContent = delta("temp") + (delta("temp") ? "°" : "");
    if ($("tempBar")) $("tempBar").style.width = `${clampPct(temp, 15, 45)}%`;
  }
  if (Number.isFinite(hum)) {
    $("humValue").textContent = nf1.format(hum);
    $("humSub").textContent = `DHT22 · ${time}`;
    $("humTrend").textContent = delta("hum") + (delta("hum") ? "%" : "");
    if ($("humBar")) $("humBar").style.width = `${clampPct(hum, 0, 100)}%`;
  }
  if (Number.isFinite(light)) {
    $("lightValue").textContent = nf0.format(light);
    $("lightSub").textContent = `BH1750 · ${time}`;
    $("lightTrend").textContent = delta("light") ? `${delta("light")}` : "";
    if ($("lightBar")) $("lightBar").style.width = `${clampPct(light, 0, 1000)}%`;
    $("lightNow").textContent = nf0.format(light);
  }

  updateComfortGauge(temp, hum, light);
  updateAlert(d);
  updateSource(d.source || ui.latest?.source);
}

function updateAlert(d) {
  const messages = [];
  const temp = Number(d.temperature);
  const hum = Number(d.humidity);
  const light = Number(d.light);

  if (temp >= 32) messages.push(`Nhiệt độ ${nf1.format(temp)}°C vượt ngưỡng 32°C`);
  if (hum >= 80) messages.push(`Độ ẩm ${nf1.format(hum)}% vượt ngưỡng 80%`);
  if (light < 100) messages.push(`Ánh sáng ${nf0.format(light)} lux thấp hơn ngưỡng 100 lux`);

  const banner = $("alertBanner");
  if (messages.length) {
    $("alertText").textContent = messages.join(" • ");
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

function updateSource(source) {
  const badge = $("sourceBadge");
  const text = $("sourceText");
  badge.classList.remove("is-esp32", "is-sim");

  if (source === "esp32") {
    badge.classList.add("is-esp32");
    text.textContent = "ESP32 THẬT";
  } else if (source === "esp32-serial") {
    badge.classList.add("is-serial");
    text.textContent = "ESP32 • USB SERIAL";
  } else if (source === "simulator") {
    badge.classList.add("is-sim");
    text.textContent = "DỮ LIỆU MÔ PHỎNG";
  } else {
    text.textContent = "ĐANG CHỜ DỮ LIỆU";
  }
}

function renderMonitoringMode() {
  const cfg = ui.monitoringConfig || {};
  const online = !!ui.node?.online;
  const badge = $("modeBadge");
  const summary = $("modeSummary");
  if (badge) {
    badge.textContent = online ? String(cfg.mode || "normal").toUpperCase() : "OFFLINE";
    badge.classList.toggle("is-offline", !online);
  }
  if (summary) {
    summary.textContent = `${cfg.interval_s ?? 5}s • T≤${cfg.temp_max ?? 35}°C • H≤${cfg.hum_max ?? 80}% • L≥${cfg.lux_min ?? 50}lx`;
  }
  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.mode === cfg.mode);
  });
}

function renderDevices() {
  renderMonitoringMode();
}

function renderNode() {
  const n = ui.node || {};
  const dot = $("nodeDot");
  const online = !!n.online;
  dot.classList.toggle("on", online);
  dot.classList.toggle("off", !online);

  $("nodeStatus").textContent = online
    ? `Mạch ${n.node_id || "cảm biến"} trực tuyến`
    : `Mạch ${n.node_id || "cảm biến"} ngoại tuyến`;
  $("nodeMeta").textContent = online
    ? `node_id: ${n.node_id || "--"} · RSSI: ${n.rssi ?? "--"} dBm · IP: ${n.ip || "--"}`
    : `node_id: ${n.node_id || "--"} · Mất kết nối MQTT`;
  renderMonitoringMode();
  renderMetrics();
}

function renderLatency() {
  renderMonitoringMode();
}

function renderLogs() {
  const list = $("logList");
  if (!ui.logs.length) {
    list.innerHTML = '<div class="log-empty">Đang chờ sự kiện từ đám mây...</div>';
    return;
  }
  list.innerHTML = ui.logs
    .slice(0, 8)
    .map((entry) => {
      const level = (entry.level || "INFO").toUpperCase();
      const time = fmtTime(entry.ts);
      const msg = escapeHtml(entry.message || entry.topic || "");
      return `<div class="log-item" data-level="${level}">
        <span class="log-time">${time}</span>
        <span class="log-level">${level}</span>
        <span class="log-msg" title="${msg}">${msg}</span>
      </div>`;
    })
    .join("");
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function addLog(entry) {
  ui.logs.unshift(entry);
  ui.logs = ui.logs.slice(0, 20);
  renderLogs();
}

function setMqtt(connected) {
  ui.mqttConnected = connected;
  const pill = $("mqttPill");
  pill.classList.toggle("is-on", connected);
  pill.classList.toggle("is-off", !connected);
  $("mqttText").textContent = connected ? "Đám mây: đã kết nối" : "Đám mây: mất kết nối";
  renderDevices();
}

function setWs(connected) {
  ui.wsConnected = connected;
  const pill = $("wsPill");
  pill.classList.toggle("is-on", connected);
  pill.classList.toggle("is-off", !connected);
  $("wsText").textContent = connected ? "Realtime" : "Đang kết nối lại";
}

function toast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.hidden = false;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => {
    el.hidden = true;
  }, 3200);
}

/* ------------------------------- API ------------------------------- */
async function fetchState() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    applySnapshot(data);
  } catch (err) {
    toast(`Không tải được trạng thái: ${err.message}`, true);
  }
}

function applySnapshot(data) {
  ui.latest = data.latest || null;
  ui.devices = data.devices || ui.devices;
  ui.node = data.node || ui.node;
  ui.lastAck = data.last_ack || null;
  ui.broker = data.broker || ui.broker;
  ui.topics = data.topics || {};
  ui.monitoringConfig = data.monitoring_config || ui.monitoringConfig;
  ui.voiceInputMode = data.voice_input_mode === "lcd" ? "lcd" : "text";
  ui.dbCount = data.db_count || 0;

  setMqtt(!!data.mqtt_connected);
  setHistory(data.history || []);
  ui.logs = data.logs || [];
  renderLogs();
  renderMetrics();
  renderDevices();
  renderNode();
  renderLatency();
  if (typeof renderVoiceMode === "function") renderVoiceMode();
  updateSource(data.source || data.latest?.source);

  $("footerBroker").textContent = `${ui.broker}${data.tls ? " (TLS)" : ""}`;
  $("footerTopic").textContent = ui.topics.sensors || "--";
  $("footerRows").textContent = nf0.format(ui.dbCount);
}

async function sendControl(device, state) {
  if (ui.pending.has(device)) return;
  if (ui.latest?.source !== "esp32") {
    toast("Board 2 chưa nạp firmware Wi-Fi; hiện chỉ đọc cảm biến qua USB serial.", true);
    renderDevices();
    return;
  }
  if (!ui.mqttConnected) {
    toast("Chưa kết nối MQTT Cloud, không thể gửi lệnh.", true);
    renderDevices();
    return;
  }

  const timer = setTimeout(() => {
    ui.pending.delete(device);
    renderDevices();
    toast(`Không nhận được ACK cho ${device.toUpperCase()} sau 6 giây.`, true);
  }, 6000);

  ui.pending.set(device, { timer });
  renderDevices();

  try {
    const res = await fetch("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device, state }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(body.detail || `HTTP ${res.status}`);
    }
    ui.pending.get(device).requestId = body.request_id;
    toast(`Đã gửi lệnh: ${device.toUpperCase()} → ${state}. Đang chờ xác nhận...`);
  } catch (err) {
    clearTimeout(timer);
    ui.pending.delete(device);
    renderDevices();
    toast(`Gửi lệnh thất bại: ${err.message}`, true);
  }
}

/* ------------------------------- WebSocket ------------------------------- */
function connectWS() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ui.ws = ws;

  ws.onopen = () => {
    setWs(true);
    clearTimeout(ui.reconnectTimer);
  };

  ws.onmessage = (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch {
      return;
    }
    handleMessage(msg);
  };

  ws.onclose = () => {
    setWs(false);
    clearTimeout(ui.reconnectTimer);
    ui.reconnectTimer = setTimeout(connectWS, 2000);
  };

  ws.onerror = () => {
    try {
      ws.close();
    } catch {}
  };
}

/* ------------------------------- AI Command & Voice Input ------------------------------- */
function renderAIResult(aiResponse, data) {
  const transcriptLine = data.transcript
    ? `<div class="tools-info"><strong>Đã nghe:</strong> "${escapeHtml(data.transcript)}"</div>`
    : "";
  const timingParts = [];
  if (data.stt_ms) timingParts.push(`STT ${data.stt_ms}ms`);
  if (data.llm_ms) timingParts.push(`LLM ${data.llm_ms}ms`);
  if (data.tts_ms) timingParts.push(`TTS ${data.tts_ms}ms`);
  const timingLine = timingParts.length
    ? `<div class="tools-info">${timingParts.join(" • ")}</div>`
    : "";

  aiResponse.innerHTML = `
    <div class="response">
      <div class="timestamp">${fmtTime(data.timestamp || new Date())}</div>
      ${transcriptLine}
      <pre class="ai-output" aria-live="polite">${escapeHtml(data.response || data.reply || "")}</pre>
      ${timingLine}
    </div>
  `;

  if (data.audio_mp3_url && (data.source === "web_mic" || data.source === "web_text")) {
    const player = $("aiAudioPlayer");
    if (player) {
      player.src = data.audio_mp3_url;
      player.play().catch(() => {});
    }
  }
}

function renderVoiceMode() {
  const mode = ui.voiceInputMode === "lcd" ? "lcd" : "text";
  document.querySelectorAll(".vmode-btn").forEach((btn) => {
    const active = btn.dataset.vmode === mode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  const hint = $("voiceModeHint");
  if (hint) {
    hint.textContent =
      mode === "lcd"
        ? "Đang bật Nói lệnh (LCD) • Chỉ nhận âm thanh từ màn hình ESP32-S3"
        : "Đang bật Gửi lệnh AI trên Web • Mic màn hình LCD tạm tắt";
  }
  const lcdBanner = $("lcdListenBanner");
  if (lcdBanner) {
    lcdBanner.hidden = mode !== "lcd";
  }
  const input = $("aiInput");
  const submitBtn = $("aiSubmitBtn");
  if (input) input.disabled = mode === "lcd";
  if (submitBtn) submitBtn.disabled = mode === "lcd";
  document.querySelectorAll(".quick-chip").forEach((chip) => {
    chip.disabled = mode === "lcd";
  });
}

function initAICommand() {
  const form = $("aiCommandForm");
  const input = $("aiInput");
  const aiResponse = $("aiResponse");
  if (!form || !input || !aiResponse) return;

  async function submitTextCommand(command) {
    if (ui.voiceInputMode === "lcd") {
      toast("Đang ở chế độ Nói lệnh (LCD). Chuyển switch sang 'Gửi lệnh AI' để gõ lệnh.", true);
      return;
    }
    const cleanCmd = String(command || "").trim();
    if (!cleanCmd) return;

    aiResponse.innerHTML = `
      <div class="loading">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"></circle><path d="M12 6v6l4-2"></path></svg>
        <span>Đang xử lý lệnh: "${escapeHtml(cleanCmd)}"...</span>
      </div>
    `;

    try {
      const res = await fetch("/api/ai/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: cleanCmd }),
      });

      if (!res.ok) {
        let msgErr = `HTTP ${res.status}`;
        try {
          const errJson = await res.json();
          if (errJson?.detail) msgErr = errJson.detail;
        } catch {}
        throw new Error(msgErr);
      }

      const data = await res.json();
      renderAIResult(aiResponse, data);
    } catch (err) {
      aiResponse.innerHTML = `
        <div class="error">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"></circle><line x1="15" y1="9" x2="9" y2="15"></line><line x1="9" y1="9" x2="15" y2="15"></line></svg>
          <span>Lỗi khi gọi AI: ${escapeHtml(err.message)}</span>
        </div>
      `;
    }
  }

  document.querySelectorAll(".vmode-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const targetMode = btn.dataset.vmode === "lcd" ? "lcd" : "text";
      try {
        const res = await fetch("/api/voice_mode", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: targetMode }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        ui.voiceInputMode = data.mode === "lcd" ? "lcd" : "text";
        renderVoiceMode();
        toast(
          ui.voiceInputMode === "lcd"
            ? "Đã chuyển sang Nói lệnh (LCD): nói trực tiếp vào màn hình ESP32-S3"
            : "Đã chuyển sang Gửi lệnh AI trên Web (Mic LCD tạm tắt)"
        );
      } catch (err) {
        toast(`Đổi chế độ thất bại: ${err.message}`, true);
      }
    });
  });

  document.querySelectorAll(".quick-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const cmd = chip.dataset.cmd || "";
      if (!cmd) return;
      input.value = cmd;
      submitTextCommand(cmd).then(() => {
        input.value = "";
      });
    });
  });

  renderVoiceMode();

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const command = input.value.trim();
    if (!command) return;
    input.value = "";
    await submitTextCommand(command);
  });
}

function handleMessage(msg) {
  switch (msg.type) {
    case "snapshot":
      applySnapshot(msg.data);
      break;

    case "sensor": {
      const d = msg.data;
      ui.latest = d;
      pushPoint(d);
      if (!ui.node) ui.node = {};
      if (!ui.node.online) {
        ui.node.online = true;
        renderNode();
      }
      renderMetrics();
      updateSource(d.source);
      break;
    }

    case "status": {
      const d = msg.data;
      ui.node = { ...ui.node, ...d };
      if (d.online === false) {
        ui.latest = null;
      }
      if (d.devices) {
        for (const device of ["led", "relay"]) {
          if (d.devices[device] && !ui.pending.has(device)) {
            ui.devices[device] = String(d.devices[device]).toUpperCase();
          }
        }
      }
      renderNode();
      renderDevices();
      break;
    }

    case "ack": {
      const d = msg.data;
      ui.lastAck = d;
      const device = String(d.device || "").toLowerCase();
      if (d.result === "ok" && ui.devices[device] !== undefined) {
        ui.devices[device] = String(d.state || "").toUpperCase();
      }
      const pending = ui.pending.get(device);
      if (pending) {
        clearTimeout(pending.timer);
        ui.pending.delete(device);
      }
      renderDevices();
      renderLatency();
      if (d.result === "ok") {
        toast(
          `Đã xác nhận: ${device.toUpperCase()} → ${d.state}` +
            (d.latency_ms != null ? ` (RTT ${nf0.format(d.latency_ms)} ms)` : "")
        );
      } else {
        toast(`Thiết bị báo lỗi: ${d.error || d.result}`, true);
      }
      break;
    }

    case "mqtt":
      setMqtt(!!msg.data?.connected);
      break;

    case "log":
      addLog(msg.data);
      break;

    case "monitoring_mode": {
      if (msg.data?.config) {
        ui.monitoringConfig = msg.data.config;
        renderMonitoringMode();
      }
      break;
    }

    case "voice_mode": {
      const nextMode = msg.mode || msg.data?.mode;
      if (nextMode === "text" || nextMode === "web" || nextMode === "lcd") {
        ui.voiceInputMode = nextMode === "lcd" ? "lcd" : "text";
        renderVoiceMode();
      }
      break;
    }

    case "system_reset": {
      applyClientResetUI();
      toast("Hệ thống đã được đặt lại về trạng thái vừa mở.");
      break;
    }

    case "ai_response": {
      const aiResponse = $("aiResponse");
      if (aiResponse && msg.data) {
        renderAIResult(aiResponse, msg.data);
      }
      break;
    }

    case "alert": {
      // Xử lý cảnh báo vượt ngưỡng realtime qua WebSocket
      const alertText = msg.data?.message || "";
      if (alertText) {
        $("alertBanner").hidden = false;
        $("alertText").textContent = alertText;
        
        // Thêm log về cảnh báo này vào nhật ký hệ thống
        addLog({
          level: "ALERT",
          message: `[CẢNH BÁO] ${alertText}`,
          ts: msg.data.timestamp || new Date().toISOString(),
        });
      }
      break;
    }

    default:
      break;
  }
}

/* ------------------------------- Clock ------------------------------- */
function tickClock() {
  const now = new Date();
  $("clock").textContent = now.toLocaleTimeString("vi-VN", { hour12: false });
  $("dateLabel").textContent = now.toLocaleDateString("vi-VN", {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

/* ------------------------------- Reset & Nav ------------------------------- */
function applyClientResetUI() {
  ui.voiceInputMode = "text";
  renderVoiceMode();

  const player = $("aiAudioPlayer");
  if (player) {
    try {
      player.pause();
      player.removeAttribute("src");
      player.load();
    } catch {}
  }

  const input = $("aiInput");
  if (input) input.value = "";

  const aiResponse = $("aiResponse");
  if (aiResponse) {
    aiResponse.innerHTML =
      '<p class="placeholder">Đã đặt lại về trạng thái ban đầu (Gửi lệnh AI • Xóa cache âm thanh &amp; bộ nhớ hội thoại)...</p>';
  }
}

async function resetSystemState() {
  const btns = ["resetSystemBtn", "aiResetBtn", "subResetBtn"]
    .map((id) => $(id))
    .filter(Boolean);
  btns.forEach((b) => {
    b.disabled = true;
  });
  try {
    const res = await fetch("/api/system/reset", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    applyClientResetUI();
    toast("Đã đặt lại hệ thống về trạng thái vừa mở (Gửi lệnh AI).");
  } catch (err) {
    toast(`Reset thất bại: ${err.message}`, true);
  } finally {
    btns.forEach((b) => {
      b.disabled = false;
    });
  }
}

/* ------------------------------- Init ------------------------------- */
document.addEventListener("DOMContentLoaded", () => {
  initCharts();
  tickClock();
  setInterval(tickClock, 1000);
  setMqtt(false);
  setWs(false);
  renderDevices();
  renderNode();

  document.querySelectorAll(".nav-item").forEach((link) => {
    link.addEventListener("click", () => {
      document.querySelectorAll(".nav-item").forEach((el) => el.classList.remove("is-active"));
      link.classList.add("is-active");
    });
  });

  ["resetSystemBtn", "aiResetBtn", "subResetBtn"].forEach((id) => {
    const btn = $(id);
    if (btn) btn.addEventListener("click", resetSystemState);
  });

  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const mode = btn.dataset.mode || "normal";
      const interval_s = Number(btn.dataset.interval || 5);
      const temp_max = Number(btn.dataset.temp || 35);
      try {
        const res = await fetch("/api/monitoring_mode", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode, interval_s, temp_max }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        ui.monitoringConfig = data.config;
        renderMonitoringMode();
        toast(`Đã chuyển sang chế độ ${mode.toUpperCase()} (${interval_s}s)`);
      } catch (err) {
        toast(`Đổi chế độ thất bại: ${err.message}`, true);
      }
    });
  });

  initAICommand(); // Khởi tạo ô nhập lệnh AI & Micro
  
  fetchState().then(() => connectWS());
});
