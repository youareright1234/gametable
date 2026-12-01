// GameTable Simulator: zeigt Matrix (0x01 | W | H | rgb… | 4 Felder × rgb) und Statusanzeige (0x02 | 32 Bytes).
"use strict";

const matrixCanvas = document.getElementById("matrix");
const statusCanvas = document.getElementById("status");
const connEl = document.getElementById("conn");
const infoEl = document.getElementById("info");
const lampEls = [...document.querySelectorAll(".lamp")];   // von links nach rechts

const STATUS_W = 32, STATUS_H = 8;
const STATUS_ON = "#ff3b2f", STATUS_OFF = "#2a0d0b";

let matrix = { w: 14, h: 11, rgb: new Uint8Array(14 * 11 * 3), lamps: new Uint8Array(12) };
let statusBits = new Uint8Array(32);
let frames = 0, fps = 0, lastFpsT = performance.now();
let dirty = true;

// Canvas in Gerätepixeln anlegen, damit die LEDs auch auf HiDPI scharf sind
function fit(canvas, cols, rows) {
  const cssW = canvas.clientWidth;
  const cell = cssW / cols;
  const dpr = window.devicePixelRatio || 1;
  canvas.style.height = `${cell * rows}px`;
  canvas.width = Math.round(cssW * dpr);
  canvas.height = Math.round(cell * rows * dpr);
  return cell * dpr;
}

function drawMatrix() {
  const { w, h, rgb } = matrix;
  const cell = fit(matrixCanvas, w, h);
  const ctx = matrixCanvas.getContext("2d");
  ctx.clearRect(0, 0, matrixCanvas.width, matrixCanvas.height);
  const r = cell * 0.36;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 3;
      const R = rgb[i], G = rgb[i + 1], B = rgb[i + 2];
      const cx = (x + 0.5) * cell, cy = (y + 0.5) * cell;
      const lit = R + G + B > 0;
      if (lit) {   // weicher Schein wie bei einer diffusen LED
        const glow = ctx.createRadialGradient(cx, cy, r * 0.3, cx, cy, cell * 0.75);
        glow.addColorStop(0, `rgba(${R},${G},${B},0.55)`);
        glow.addColorStop(1, `rgba(${R},${G},${B},0)`);
        ctx.fillStyle = glow;
        ctx.fillRect(cx - cell, cy - cell, cell * 2, cell * 2);
      }
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = lit ? `rgb(${R},${G},${B})` : "#16181c";
      ctx.fill();
    }
  }
}

function drawStatus() {
  const cell = fit(statusCanvas, STATUS_W, STATUS_H);
  const ctx = statusCanvas.getContext("2d");
  ctx.clearRect(0, 0, statusCanvas.width, statusCanvas.height);
  const r = cell * 0.38;
  for (let y = 0; y < STATUS_H; y++) {
    for (let x = 0; x < STATUS_W; x++) {
      const on = statusBits[y * 4 + (x >> 3)] & (0x80 >> (x & 7));
      ctx.beginPath();
      ctx.arc((x + 0.5) * cell, (y + 0.5) * cell, r, 0, Math.PI * 2);
      ctx.fillStyle = on ? STATUS_ON : STATUS_OFF;
      ctx.fill();
    }
  }
}

function drawLamps() {
  lampEls.forEach((el, i) => {
    const R = matrix.lamps[i * 3] ?? 0, G = matrix.lamps[i * 3 + 1] ?? 0, B = matrix.lamps[i * 3 + 2] ?? 0;
    el.style.backgroundColor = R + G + B > 0 ? `rgb(${R},${G},${B})` : "";
    el.style.boxShadow = R + G + B > 0 ? `0 0 14px rgba(${R},${G},${B},0.6)` : "";
  });
}

function render() {
  if (dirty) {
    drawMatrix();
    drawLamps();
    drawStatus();
    dirty = false;
  }
  requestAnimationFrame(render);
}

// --- Ton: Browser erlauben Audio erst nach einem Klick ---------------------------------
const soundBtn = document.getElementById("sound");
let audio = null;
const buffers = new Map();
soundBtn.addEventListener("click", () => {
  if (!audio) audio = new AudioContext();
  const on = soundBtn.getAttribute("aria-pressed") !== "true";
  soundBtn.setAttribute("aria-pressed", String(on));
  soundBtn.textContent = on ? "🔊 Ton an" : "🔇 Ton aus";
  if (on) audio.resume(); else audio.suspend();
});

async function playSound(url, volume) {
  if (!audio || audio.state !== "running") return;
  if (!buffers.has(url)) {
    buffers.set(url, fetch(url).then((r) => r.arrayBuffer()).then((d) => audio.decodeAudioData(d)).catch(() => null));
  }
  const buf = await buffers.get(url);
  if (!buf) return;
  const src = audio.createBufferSource();
  const gain = audio.createGain();
  gain.gain.value = volume;
  src.buffer = buf;
  src.connect(gain).connect(audio.destination);
  src.start();
}

function onMessage(ev) {
  if (typeof ev.data === "string") {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.t === "sim.sound") playSound(msg.url, msg.volume ?? 1);
    if (msg.t === "sim.net") showNet(msg);
    return;
  }
  if (!(ev.data instanceof ArrayBuffer)) return;
  const buf = new Uint8Array(ev.data);
  if (buf[0] === 0x01) {
    const size = buf[1] * buf[2] * 3;
    matrix = { w: buf[1], h: buf[2], rgb: buf.subarray(3, 3 + size), lamps: buf.subarray(3 + size) };
    frames++;
  } else if (buf[0] === 0x02) {
    statusBits = buf.subarray(1);
  }
  dirty = true;
}

function updateInfo() {
  const now = performance.now();
  fps = frames * 1000 / (now - lastFpsT);
  frames = 0;
  lastFpsT = now;
  infoEl.textContent = `Matrix ${matrix.w}×${matrix.h} · ${fps.toFixed(1)} FPS empfangen`;
}

// --- Netzwerk (Fake-netd): Zustand zeigen, Ereignisse auslösen ----------------------------
const NET_MODES = {
  connecting_known: "verbinde mit bekanntem WLAN", scanning: "sucht WLANs", hotspot_setup: "Hotspot · Einrichtung",
  hotspot_offline: "Hotspot · offline", connecting_new: "verbindet mit neuem WLAN", online: "online",
};
let simWs = null;
function showNet(msg) {
  const st = msg.state;
  document.getElementById("net").hidden = false;
  const mode = document.getElementById("net-mode");
  mode.textContent = NET_MODES[st.mode] ?? st.mode;
  mode.className = `conn ${st.mode === "online" || st.mode === "hotspot_offline" ? "ok" : "off"}`;
  document.getElementById("net-fake").hidden = !msg.fake;
  document.getElementById("net-buttons").querySelectorAll("button").forEach((b) => { b.hidden = !msg.fake; });
  const parts = [st.ssid && `WLAN ${st.ssid}`, st.ip && `IP ${st.ip}`, st.error && `Fehler: ${st.error}`].filter(Boolean);
  document.getElementById("net-info").textContent = parts.join(" · ") || "–";
}
document.getElementById("net-buttons").addEventListener("click", (e) => {
  const ev = e.target.closest("button[data-ev]")?.dataset.ev;
  if (ev && simWs?.readyState === WebSocket.OPEN) simWs.send(JSON.stringify({ t: "sim.net_event", event: ev }));
});

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/sim/ws`);
  simWs = ws;
  ws.binaryType = "arraybuffer";
  ws.onopen = () => { connEl.textContent = "verbunden"; connEl.className = "conn ok"; };
  ws.onmessage = onMessage;
  ws.onclose = () => {
    connEl.textContent = "getrennt – verbinde neu …";
    connEl.className = "conn off";
    setTimeout(connect, 1000);   // z. B. nach Auto-Reload des Servers
  };
}

window.addEventListener("resize", () => { dirty = true; });
setInterval(updateInfo, 1000);
connect();
requestAnimationFrame(render);
