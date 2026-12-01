// Spielansicht der Shell: lädt das Controller-Modul des Spiels (dynamischer Import) und gibt ihm
// eine schmale Sicht auf die Verbindung (pb). Countdown, Pause und Ergebnis zeigt die Shell selbst.
import { keepAwake } from "/static/wake.js";

const $ = (id) => document.getElementById(id);

// --- Töne und Vibration (fx vom Server) --------------------------------------------------
let audio = null;

// AudioContext ist erst nach einer echten Benutzergeste erlaubt. iOS-Safari akzeptiert dafür
// bei Touch nur touchend/pointerup/click – pointerdown zählt dort nicht. Zusätzlich muss iOS
// innerhalb der Geste einmal etwas abspielen (stiller Puffer), sonst bleibt der Ton gesperrt.
function unlockAudio() {
  const Ctx = window.AudioContext || window.webkitAudioContext;   // iOS < 14.5: nur webkit
  if (!Ctx) return;
  try {
    // iOS 17+: Töne auch bei Stummschalter wie Medien abspielen (sonst stumm wie Klingelton)
    if (navigator.audioSession) navigator.audioSession.type = "playback";
  } catch { /* nicht unterstützt */ }
  if (!audio) audio = new Ctx();
  if (audio.state !== "running") {
    audio.resume?.();
    const src = audio.createBufferSource();
    src.buffer = audio.createBuffer(1, 1, 22050);
    src.connect(audio.destination);
    src.start(0);
  }
}
for (const ev of ["pointerup", "touchend", "click", "keydown"]) {
  document.addEventListener(ev, unlockAudio, { capture: true, passive: true });
}

// Klangdateien des Spiels (/games/<id>/sounds/<name>.wav), einmal geladen und dekodiert
const buffers = new Map();

async function loadBuffer(url) {
  if (!buffers.has(url)) {
    buffers.set(url, fetch(url)
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(r.status))))
      .then((data) => audio.decodeAudioData(data))
      .catch(() => null));
  }
  return buffers.get(url);
}

export async function playSound(name, gameId = null, volume = 1) {
  if (!audio || audio.state !== "running") return;
  const url = name.startsWith("/") ? name : gameId ? `/games/${gameId}/sounds/${name}.wav` : `/static/sounds/${name}.wav`;
  const buf = await loadBuffer(url);
  if (buf) {
    const src = audio.createBufferSource();
    const gain = audio.createGain();
    gain.gain.value = volume;
    src.buffer = buf;
    src.connect(gain).connect(audio.destination);
    src.start();
  } else {
    beep();   // Datei fehlt → kurzer Piepton
  }
}

function beep(freq = 660, dur = 0.05) {
  const osc = audio.createOscillator();
  const gain = audio.createGain();
  osc.type = "square";
  osc.frequency.value = freq;
  gain.gain.setValueAtTime(0.06, audio.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.0001, audio.currentTime + dur);
  osc.connect(gain).connect(audio.destination);
  osc.start();
  osc.stop(audio.currentTime + dur);
}

/** Gibt false zurück, wenn der Browser die Vibration ablehnt (oder keine kann, z. B. iPhone). */
export function vibrate(pattern) {
  try { return navigator.vibrate?.(pattern) ?? false; } catch { return false; }
}

// --- Spielansicht ----------------------------------------------------------------------------
export class GameView {
  constructor(client) {
    this.client = client;
    this.module = null;
    this.loaded = null;           // game.load-Daten
    this.listeners = {};
    this._token = 0;
    $("game-pause").addEventListener("click", () => client.send("game.pause", {}));
    $("game-overlay").addEventListener("click", (e) => {
      if (e.target.closest("[data-resume]")) client.send("game.pause", {});
    });
    $("game-quit").addEventListener("click", () => {
      if (confirm("Spiel wirklich abbrechen?")) client.send("game.quit", {});
    });
  }

  get active() { return this.loaded !== null; }

  async load(d) {
    if (this.loaded?.controller_url === d.controller_url && this.module) {
      this.loaded = d;            // Reconnect: Controller bleibt montiert
      return;
    }
    this.unload();
    this.loaded = d;
    const token = ++this._token;
    $("game-name").textContent = d.name;
    $("game-overlay").hidden = true;
    $("game-result").hidden = true;
    const root = $("game-root");
    root.replaceChildren();
    try {
      const mod = await import(d.controller_url);
      if (token !== this._token) return;   // inzwischen anderes Spiel geladen
      this.module = mod;
      mod.mount(root, this._pb(d));
    } catch (err) {
      console.error(err);
      root.textContent = "Der Controller konnte nicht geladen werden.";
    }
  }

  _pb(d) {
    const me = this.client.me;
    this.listeners = {};
    return {
      me: { pid: me.pid, name: me.name, color: d.color, seat: d.seat },
      players: d.players,
      send: (data) => this.client.send("in", data),
      rtt: () => this.client.rtt,        // letzte Ping-Zeit in ms, z. B. für faire Reaktionszeiten
      on: (evt, fn) => { (this.listeners[evt] ??= []).push(fn); },
      sound: { play: playSound },
      vibrate,
      layout: { lockPortrait: () => screen.orientation?.lock?.("portrait").catch(() => {}) },
      wakeLock: keepAwake,               // Bildschirm an lassen (siehe /static/wake.js)
    };
  }

  emit(evt, data) {
    for (const fn of this.listeners[evt] ?? []) {
      try { fn(data); } catch (err) { console.error(err); }
    }
  }

  countdown(n) {
    const o = $("game-overlay");
    o.hidden = false;
    o.textContent = n;
    clearTimeout(this._cdTimer);
    this._cdTimer = setTimeout(() => { if (o.textContent === String(n)) o.hidden = true; }, 1100);
    this.emit("countdown", n);
  }

  paused(d) {
    const info = typeof d === "boolean" ? { paused: d } : d;
    const p = info.paused;
    const o = $("game-overlay");
    o.hidden = !p;
    o.classList.toggle("pause", p);
    if (p) {
      const why = info.waiting?.length ? `Warte auf ${info.waiting.map(escapeHtml).join(", ")}`
        : info.by ? `${escapeHtml(info.by)} hat pausiert` : "";
      o.innerHTML = `<div class="pause-box"><div class="pause-title">Pause</div>
        ${why ? `<p>${why}</p>` : ""}
        ${this.isHost && !info.waiting?.length ? '<button class="btn big primary" data-resume>Weiter spielen</button>' : ""}
        ${!this.isHost ? "<p class=\"hint\">Es geht weiter, sobald der Spielleiter fortsetzt.</p>" : ""}</div>`;
    } else {
      o.textContent = "";
    }
    $("game-pause").textContent = p ? "▶ Weiter" : "⏸ Pause";
    this.emit("paused", p);
  }

  over(result) {
    this.emit("over", result);
    const box = $("game-result");
    if (result) {
      const me = this.client.me?.pid;
      const won = result.winners.includes(me);
      const place = (result.ranking ?? []).indexOf(me) + 1;
      box.innerHTML = `<div class="result-title">${won ? "Gewonnen! 🎉" : place ? `Platz ${place}` : "Spiel vorbei"}</div>
        <div>${escapeHtml(result.text)}</div>`;
      box.hidden = false;
      vibrate(won ? [80, 60, 80, 60, 200] : [300]);
    }
    $("game-overlay").hidden = true;
  }

  setHost(isHost) {
    this.isHost = isHost;
    $("game-host").hidden = !isHost;
  }

  unload() {
    try { this.module?.unmount?.(); } catch (err) { console.error(err); }
    this.module = null;
    this.loaded = null;
    this.listeners = {};
    $("game-root").replaceChildren();
  }
}

export function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
