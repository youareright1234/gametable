// LEDtris-Controller: eine große Wischfläche, alles aus Sicht des eigenen Platzes.
// Wischen links/rechts = verschieben (je ~ein Fingerbreit ein Feld, langes Wischen schiebt mehrere),
// Tippen = drehen, schnell nach unten wischen = fallen lassen. Sendet {act: "left"|"right"|"rotate"|"drop"}.
// Am PC: ← → verschieben, ↑ drehen, ↓ oder Leertaste fallen lassen (auch A D W S).

const STEP_PX = 30;          // Fingerweg pro Feld beim seitlichen Wischen
const DROP_PX = 60;          // so weit nach unten …
const DROP_MS = 350;         // … in höchstens dieser Zeit = fallen lassen
const TAP_PX = 12;           // weniger Bewegung = Tippen
const TAP_MS = 300;

const SEAT_NAMES = { N: "Nord", E: "Ost", S: "Süd", W: "West" };

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "ltr";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="ltr-head">
      <div class="ltr-box"><div class="ltr-k">Punkte</div><div class="ltr-v ltr-score">0</div></div>
      <div class="ltr-box ltr-other"><div class="ltr-k ltr-other-k"></div><div class="ltr-v ltr-other-v">–</div></div>
      <div class="ltr-box"><div class="ltr-k">Zeit</div><div class="ltr-v ltr-time">–</div></div>
      <div class="ltr-box ltr-next-box"><div class="ltr-k">Nächster</div><div class="ltr-next"></div></div>
    </div>
    <div class="ltr-seat">Du spielst an der ${SEAT_NAMES[pb.me.seat] ?? pb.me.seat}seite</div>
    <div class="ltr-pad" aria-label="Wischfläche: wischen zum Verschieben, tippen zum Drehen, nach unten wischen zum Fallenlassen">
      <div class="ltr-hint"><span>⟵ wischen ⟶</span><span>tippen = drehen</span><span>⇣ schnell nach unten = fallen lassen</span></div>
    </div>
    <p class="ltr-keys">am PC: ← → verschieben · ↑ drehen · ↓ oder Leertaste fallen lassen</p>
    <div class="ltr-out" hidden>Zu hoch gestapelt – für dich ist die Runde vorbei.</div>`;
  root.append(ui);

  const pad = ui.querySelector(".ltr-pad");
  const send = (act) => {
    pb.send({ act });
    pad.classList.remove("pulse");
    void pad.offsetWidth;            // Animation neu starten
    pad.classList.add("pulse");
  };

  // --- Gesten ------------------------------------------------------------------------------
  let g = null;   // {id, x0, y0, t0, lastX, moved}
  pad.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    pad.setPointerCapture?.(e.pointerId);
    g = { id: e.pointerId, x0: e.clientX, y0: e.clientY, t0: performance.now(), lastX: e.clientX, moved: false, dropped: false };
  });
  pad.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id || g.dropped) return;
    const dy = e.clientY - g.y0;
    if (dy > DROP_PX && performance.now() - g.t0 < DROP_MS && dy > Math.abs(e.clientX - g.x0) * 1.5) {
      g.dropped = true;
      send("drop");
      return;
    }
    while (e.clientX - g.lastX >= STEP_PX) { g.lastX += STEP_PX; g.moved = true; send("right"); }
    while (g.lastX - e.clientX >= STEP_PX) { g.lastX -= STEP_PX; g.moved = true; send("left"); }
  });
  const end = (e) => {
    if (!g || e.pointerId !== g.id) return;
    const dist = Math.hypot(e.clientX - g.x0, e.clientY - g.y0);
    if (!g.moved && !g.dropped && dist < TAP_PX && performance.now() - g.t0 < TAP_MS) send("rotate");
    g = null;
  };
  pad.addEventListener("pointerup", end);
  pad.addEventListener("pointercancel", () => { g = null; });
  pad.addEventListener("contextmenu", (e) => e.preventDefault());

  // --- Tastatur ----------------------------------------------------------------------------
  const KEYS = { ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right",
                 ArrowUp: "rotate", KeyW: "rotate", ArrowDown: "drop", KeyS: "drop", Space: "drop" };
  const keydown = (e) => {
    const act = KEYS[e.code];
    if (!act) return;
    e.preventDefault();
    if (e.repeat && (act === "rotate" || act === "drop")) return;   // nur Schieben wiederholt sich
    send(act);
  };
  window.addEventListener("keydown", keydown);

  // --- Anzeige -----------------------------------------------------------------------------
  const nextEl = ui.querySelector(".ltr-next");
  let lastNext = "";
  pb.on("view", (v) => {
    ui.querySelector(".ltr-score").textContent = v.score;
    const m = Math.floor(v.time_left / 60), s = String(v.time_left % 60).padStart(2, "0");
    ui.querySelector(".ltr-time").textContent = `${m}:${s}`;
    const other = ui.querySelector(".ltr-other");
    if (v.opponent) {
      ui.querySelector(".ltr-other-k").textContent = v.opponent.name;
      ui.querySelector(".ltr-other-v").textContent = v.opponent.score;
      other.classList.toggle("ahead", v.opponent.score > v.score);
    } else {
      ui.querySelector(".ltr-other-k").textContent = "Rekord";
      ui.querySelector(".ltr-other-v").textContent = v.best ?? "–";
      other.classList.toggle("ahead", false);
    }
    const key = JSON.stringify([v.next, v.next_color]);
    if (key !== lastNext) {
      lastNext = key;
      const w = Math.max(...v.next.map(([x]) => x)) + 1, h = Math.max(...v.next.map(([, y]) => y)) + 1;
      nextEl.style.gridTemplateColumns = `repeat(${w}, 1fr)`;
      nextEl.style.aspectRatio = `${w} / ${h}`;
      nextEl.style.width = `${w * 14}px`;
      const on = new Set(v.next.map(([x, y]) => `${x},${y}`));
      nextEl.innerHTML = Array.from({ length: w * h }, (_, i) =>
        `<i style="${on.has(`${i % w},${Math.floor(i / w)}`) ? `background:${v.next_color}` : ""}"></i>`).join("");
    }
    ui.querySelector(".ltr-out").hidden = !v.out;
    pad.classList.toggle("dead", v.out);
  });

  pb.layout.lockPortrait();
  pb.wakeLock();

  cleanup = [() => window.removeEventListener("keydown", keydown)];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
