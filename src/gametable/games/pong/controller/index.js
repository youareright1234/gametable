// Pong-Controller: Schieberegler – wo der Finger steht, dorthin fährt der Schläger.
// Sendet {pos: 0…1} (links → rechts aus Sicht des eigenen Platzes) bei Änderung und alle 500 ms.
// Am PC: Pfeiltasten / A und D senden {axis: -1|0|1} wie bisher.
// Option „Daumen“ (umschaltbar, Standard bleibt der Regler): Daumen irgendwo auflegen = Mitte, nach links
// oder rechts schieben fährt den Schläger, solange der Daumen dort liegt. Ohne Hinschauen bedienbar, sendet {axis}.

const PADDLE_SHARE = 3 / 9;   // Schläger 3 px auf einer 9 px langen Bahn
const DEAD_PX = 18;           // Daumen: so weit weg von der Mitte, damit der Schläger fährt
const MAX_PX = 50;            // weiter weg: die Mitte wandert mit, die Gegenrichtung geht sofort
const CTRL_KEY = "gt_pong_ctrl";

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "pong";
  ui.style.setProperty("--me", pb.me.color);
  ui.style.setProperty("--share", PADDLE_SHARE);
  ui.innerHTML = `
    <div class="pong-head">
      <span class="pong-dot"></span>
      <span class="pong-title">Pong</span>
      <span class="pong-lives" aria-live="polite"></span>
      <button class="pong-ctrl" type="button"></button>
    </div>
    <div class="pong-track" role="slider" aria-label="Schläger" aria-valuemin="0" aria-valuemax="100" tabindex="0">
      <div class="pong-rail"></div>
      <div class="pong-thumb"></div>
      <div class="pong-joy-hint"><strong>Daumen irgendwo auflegen</strong><span>Nach links oder rechts schieben fährt den Schläger.</span></div>
      <div class="pong-ring" hidden><div class="pong-knob"></div></div>
    </div>
    <p class="pong-hint"></p>
    <div class="pong-out" hidden>Du bist raus – schau den anderen zu.</div>`;
  root.append(ui);

  const track = ui.querySelector(".pong-track");
  const thumb = ui.querySelector(".pong-thumb");
  let pos = 0.5;          // 0 = ganz links, 1 = ganz rechts (eigene Sicht)
  let sentPos = null;
  let mode = "pos";       // "pos" (Regler) oder "axis" (Tastatur)
  let axis = 0;
  let frame = 0;
  let ctrl = "slider";    // "slider" (Standard) oder "thumb"
  try { ctrl = localStorage.getItem(CTRL_KEY) === "thumb" ? "thumb" : "slider"; } catch { /* egal */ }
  const ctrlBtn = ui.querySelector(".pong-ctrl");
  const ring = ui.querySelector(".pong-ring");
  const knob = ui.querySelector(".pong-knob");
  let joy = null;         // {ox}: Mitte des Daumens

  const applyCtrl = () => {
    track.dataset.ctrl = ctrl;
    ctrlBtn.textContent = ctrl === "thumb" ? "Steuerung: Daumen" : "Steuerung: Regler";
    ui.querySelector(".pong-hint").textContent = ctrl === "thumb"
      ? "Links und rechts aus deiner Sicht · am PC: ← → oder A D"
      : "Finger auf den Regler legen und schieben · am PC: ← → oder A D";
  };
  ctrlBtn.addEventListener("click", () => {
    ctrl = ctrl === "thumb" ? "slider" : "thumb";
    try { localStorage.setItem(CTRL_KEY, ctrl); } catch { /* egal */ }
    applyCtrl();
  });
  const sendAxis = (a) => {
    if (a === axis && mode === "axis") return;
    axis = a;
    mode = "axis";
    sentPos = null;
    pb.send({ axis });
    if (a) pb.vibrate?.(10);
  };
  const showRing = (x, y) => {
    const r = track.getBoundingClientRect();
    ring.style.left = `${x - r.left}px`;
    ring.style.top = `${y - r.top}px`;
    ring.hidden = false;
  };

  const draw = () => {
    thumb.style.left = `${pos * (1 - PADDLE_SHARE) * 100}%`;
    track.setAttribute("aria-valuenow", Math.round(pos * 100));
  };
  const sendPos = () => {
    frame = 0;
    if (sentPos === null || Math.abs(pos - sentPos) >= 0.005) {
      sentPos = pos;
      pb.send({ pos: Math.round(pos * 1000) / 1000 });
    }
  };
  const setFromPointer = (clientX) => {
    const rect = track.getBoundingClientRect();
    const thumbW = rect.width * PADDLE_SHARE;
    // Fingermitte = Griffmitte
    pos = Math.min(1, Math.max(0, (clientX - rect.left - thumbW / 2) / (rect.width - thumbW)));
    mode = "pos";
    draw();
    if (!frame) frame = requestAnimationFrame(sendPos);   // höchstens einmal pro Bildschirmbild
  };

  let activePointer = null;
  track.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    activePointer = e.pointerId;
    track.setPointerCapture?.(e.pointerId);
    track.classList.add("on");
    if (ctrl === "thumb") {
      joy = { ox: e.clientX };
      showRing(e.clientX, e.clientY);
      knob.style.transform = "translate(-50%, -50%)";
      return;
    }
    setFromPointer(e.clientX);
  });
  track.addEventListener("pointermove", (e) => {
    if (e.pointerId !== activePointer) return;
    if (!joy) { setFromPointer(e.clientX); return; }
    let dx = e.clientX - joy.ox;
    if (Math.abs(dx) > MAX_PX) {
      joy.ox = e.clientX - Math.sign(dx) * MAX_PX;
      dx = e.clientX - joy.ox;
      showRing(joy.ox, e.clientY);
    }
    knob.style.transform = `translate(calc(-50% + ${dx}px), -50%)`;
    sendAxis(Math.abs(dx) < DEAD_PX ? 0 : Math.sign(dx));
  });
  const release = (e) => {
    if (e.pointerId !== activePointer) return;
    activePointer = null;
    track.classList.remove("on");   // Schläger bleibt, wo er ist
    if (joy) {
      joy = null;
      ring.hidden = true;
      sendAxis(0);
    }
  };
  track.addEventListener("pointerup", release);
  track.addEventListener("pointercancel", release);
  track.addEventListener("contextmenu", (e) => e.preventDefault());

  // Tastatur: gedrückt halten = fahren (wie die KI)
  const KEYS = { ArrowLeft: -1, KeyA: -1, ArrowRight: 1, KeyD: 1 };
  const held = new Map();
  const updateAxis = () => {
    const next = Math.max(-1, Math.min(1, [...held.values()].reduce((a, b) => a + b, 0)));
    if (next !== axis || mode !== "axis") {
      axis = next;
      mode = "axis";
      sentPos = null;
      pb.send({ axis });
    }
  };
  const keydown = (e) => {
    if (!(e.code in KEYS) || e.repeat) return;
    e.preventDefault();
    held.set(e.code, KEYS[e.code]);
    updateAxis();
  };
  const keyup = (e) => {
    if (!(e.code in KEYS)) return;
    held.delete(e.code);
    updateAxis();
  };
  const blur = () => {   // Fenster verliert den Fokus → nichts bleibt hängen
    if (!held.size) return;
    held.clear();
    updateAxis();
  };
  window.addEventListener("keydown", keydown);
  window.addEventListener("keyup", keyup);
  window.addEventListener("blur", blur);

  const refresh = setInterval(() => {
    if (mode === "axis") pb.send({ axis });
    else if (sentPos !== null) pb.send({ pos: sentPos });
  }, 500);

  pb.on("view", (v) => {
    const lives = ui.querySelector(".pong-lives");
    lives.textContent = "●".repeat(v.lives) + "○".repeat(Math.max(0, v.max_lives - v.lives));
    lives.setAttribute("aria-label", `${v.lives} Leben`);
    ui.querySelector(".pong-out").hidden = v.alive;
    track.classList.toggle("dead", !v.alive);
  });

  draw();
  applyCtrl();
  pb.layout.lockPortrait();
  pb.wakeLock();

  cleanup = [
    () => clearInterval(refresh),
    () => cancelAnimationFrame(frame),
    () => window.removeEventListener("keydown", keydown),
    () => window.removeEventListener("keyup", keyup),
    () => window.removeEventListener("blur", blur),
  ];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
