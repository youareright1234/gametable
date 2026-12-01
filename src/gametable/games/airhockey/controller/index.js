// Airhockey-Controller: Das Feld ist die eigene Tischhälfte. Wo der Finger liegt, steht der Schläger.
// Oben = Mittellinie, unten = eigenes Tor (so, wie man am Tisch auf seine Hälfte schaut).
// Sendet {fwd: 0…1, right: 0…1} bei Bewegung (höchstens einmal pro Bildschirmbild) und alle 500 ms.
// fwd 0 = eigene Torlinie, 1 = Mittellinie; right 0 = links, 1 = rechts aus eigener Sicht.
// Am PC: Pfeiltasten oder WASD schieben den Schläger.

const KEY_SPEED = 0.9;        // Feldbreiten pro Sekunde mit der Tastatur
const GOAL_SHARE = 5 / 11;    // Torbreite im Verhältnis zur Schmalseite

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "ahk";
  ui.style.setProperty("--me", pb.me.color);
  ui.style.setProperty("--goal", GOAL_SHARE);
  ui.innerHTML = `
    <div class="ahk-head">
      <div class="ahk-score" aria-live="polite">
        <span class="ahk-me">0</span><span class="ahk-sep">:</span><span class="ahk-opp">0</span>
      </div>
      <div class="ahk-info"><span class="ahk-opp-name"></span><span class="ahk-time"></span></div>
    </div>
    <div class="ahk-pad" role="application" aria-label="Deine Tischhälfte: Finger auflegen und schieben">
      <div class="ahk-mid">Mittellinie</div>
      <div class="ahk-goal"></div>
      <div class="ahk-dot"></div>
    </div>
    <p class="ahk-hint">Finger auf das Feld legen und schieben · am PC: Pfeiltasten oder WASD</p>`;
  root.append(ui);

  const pad = ui.querySelector(".ahk-pad");
  const dot = ui.querySelector(".ahk-dot");
  let fwd = 0.15, right = 0.5;     // wie der Startplatz im Spiel
  let sent = null;
  let frame = 0;

  const draw = () => {
    dot.style.left = `${right * 100}%`;
    dot.style.top = `${(1 - fwd) * 100}%`;
  };
  const send = () => {
    frame = 0;
    const msg = { fwd: Math.round(fwd * 1000) / 1000, right: Math.round(right * 1000) / 1000 };
    if (sent && sent.fwd === msg.fwd && sent.right === msg.right) return;
    sent = msg;
    pb.send(msg);
  };
  const queue = () => { if (!frame) frame = requestAnimationFrame(send); };
  const clamp = (v) => Math.min(1, Math.max(0, v));
  const setFromPointer = (e) => {
    const r = pad.getBoundingClientRect();
    right = clamp((e.clientX - r.left) / r.width);
    fwd = clamp(1 - (e.clientY - r.top) / r.height);
    draw();
    queue();
  };

  let active = null;
  pad.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    active = e.pointerId;
    pad.setPointerCapture?.(e.pointerId);
    pad.classList.add("on");
    setFromPointer(e);
  });
  pad.addEventListener("pointermove", (e) => {
    if (e.pointerId === active) setFromPointer(e);
  });
  const release = (e) => {
    if (e.pointerId !== active) return;
    active = null;
    pad.classList.remove("on");    // Schläger bleibt, wo er ist
  };
  pad.addEventListener("pointerup", release);
  pad.addEventListener("pointercancel", release);
  pad.addEventListener("contextmenu", (e) => e.preventDefault());

  // Tastatur: gedrückt halten = schieben
  const KEYS = { ArrowLeft: [-1, 0], KeyA: [-1, 0], ArrowRight: [1, 0], KeyD: [1, 0],
                 ArrowUp: [0, 1], KeyW: [0, 1], ArrowDown: [0, -1], KeyS: [0, -1] };
  const held = new Map();
  let last = 0;
  let keyFrame = 0;
  const keyLoop = (t) => {
    keyFrame = 0;
    if (!held.size) return;
    const dt = last ? Math.min(0.1, (t - last) / 1000) : 0;
    last = t;
    let dx = 0, dy = 0;
    for (const [x, y] of held.values()) { dx += x; dy += y; }
    right = clamp(right + dx * KEY_SPEED * dt);
    fwd = clamp(fwd + dy * KEY_SPEED * dt);
    draw();
    send();
    keyFrame = requestAnimationFrame(keyLoop);
  };
  const keydown = (e) => {
    if (!(e.code in KEYS)) return;
    e.preventDefault();
    if (e.repeat) return;
    held.set(e.code, KEYS[e.code]);
    if (!keyFrame) { last = 0; keyFrame = requestAnimationFrame(keyLoop); }
  };
  const keyup = (e) => { held.delete(e.code); };
  const blur = () => held.clear();
  window.addEventListener("keydown", keydown);
  window.addEventListener("keyup", keyup);
  window.addEventListener("blur", blur);

  const refresh = setInterval(() => { if (sent) pb.send(sent); }, 500);

  const fmt = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  pb.on("view", (v) => {
    ui.querySelector(".ahk-me").textContent = v.goals;
    ui.querySelector(".ahk-opp").textContent = v.opp_goals;
    ui.querySelector(".ahk-opp").style.color = v.opp_color || "";
    ui.querySelector(".ahk-opp-name").textContent = v.opp_name ? `gegen ${v.opp_name} · bis ${v.to_win}` : "";
    ui.querySelector(".ahk-time").textContent = fmt(v.time_left);
  });

  draw();
  pb.layout.lockPortrait();
  pb.wakeLock();

  cleanup = [
    () => clearInterval(refresh),
    () => cancelAnimationFrame(frame),
    () => cancelAnimationFrame(keyFrame),
    () => window.removeEventListener("keydown", keydown),
    () => window.removeEventListener("keyup", keyup),
    () => window.removeEventListener("blur", blur),
  ];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
