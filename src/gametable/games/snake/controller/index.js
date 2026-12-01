// Snake-Controller: blind bedienbar – man schaut auf den Tisch, nicht aufs Handy.
// Die ganze Fläche ist die Steuerung, es gibt nichts zu treffen: Daumen irgendwo auflegen = Mitte.
// Ein Stück nach oben/unten/links/rechts schieben biegt in diese Richtung ab, aus Sicht des eigenen
// Platzes ("oben" = vom Platz weg). Daumen liegen lassen und weiterschieben für die nächste Kurve.
// Sendet {dir}. Jede erkannte Kurve vibriert kurz (nur Android; iPhone erlaubt Webseiten kein Vibrieren).
// Am PC: Pfeiltasten oder W A S D.

const DEAD_PX = 22;          // so weit muss der Daumen von der Mitte weg, damit es zählt
const MAX_PX = 56;           // weiter weg: die Mitte wandert mit, damit Gegenrichtungen schnell gehen

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "snk";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="snk-head">
      <div class="snk-box"><div class="snk-k">Punkte</div><div class="snk-v snk-points">0</div></div>
      <div class="snk-box"><div class="snk-k">Zeit</div><div class="snk-v snk-time">–</div></div>
      <div class="snk-box"><div class="snk-k">Runde</div><div class="snk-v snk-round">1</div></div>
    </div>
    <div class="snk-msg" hidden></div>
    <div class="snk-pad">
      <div class="snk-thumb-hint">
        <strong>Daumen irgendwo auflegen</strong>
        <span>und in die Richtung schieben, in die die Schlange auf dem Tisch fahren soll</span>
      </div>
      <div class="snk-ring" hidden><div class="snk-knob"></div></div>
    </div>
    <p class="snk-hint">Mitte ist da, wo dein Daumen landet. „Oben“ heißt: von deinem Platz weg. Am PC: Pfeiltasten.</p>
    <ol class="snk-table"></ol>`;
  root.append(ui);

  const pad = ui.querySelector(".snk-pad");
  const ring = ui.querySelector(".snk-ring");
  const knob = ui.querySelector(".snk-knob");

  const feedback = () => {
    pb.vibrate?.(15);
    pad.classList.remove("hit");
    void pad.offsetWidth;
    pad.classList.add("hit");
  };

  // --- Daumen-Joystick --------------------------------------------------------------------
  let g = null;   // {id, ox, oy, last}
  const showRing = (x, y) => {
    const r = pad.getBoundingClientRect();
    ring.style.left = `${x - r.left}px`;
    ring.style.top = `${y - r.top}px`;
    ring.hidden = false;
  };
  pad.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    pad.setPointerCapture?.(e.pointerId);
    g = { id: e.pointerId, ox: e.clientX, oy: e.clientY, last: null };
    showRing(e.clientX, e.clientY);
    knob.style.transform = "translate(-50%, -50%)";
  });
  pad.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id) return;
    let dx = e.clientX - g.ox, dy = e.clientY - g.oy;
    const dist = Math.hypot(dx, dy);
    if (dist > MAX_PX) {               // Mitte zieht hinterher
      g.ox = e.clientX - (dx / dist) * MAX_PX;
      g.oy = e.clientY - (dy / dist) * MAX_PX;
      dx = e.clientX - g.ox;
      dy = e.clientY - g.oy;
      showRing(g.ox, g.oy);
    }
    knob.style.transform = `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px))`;
    if (Math.hypot(dx, dy) < DEAD_PX) {
      g.last = null;                   // zurück in der Mitte: dieselbe Richtung zählt wieder
      return;
    }
    const dir = Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "right" : "left") : (dy > 0 ? "down" : "up");
    if (dir !== g.last) {
      g.last = dir;
      pb.send({ dir });
      feedback();
    }
  });
  const end = (e) => {
    if (!g || e.pointerId !== g.id) return;
    g = null;
    ring.hidden = true;
  };
  pad.addEventListener("pointerup", end);
  pad.addEventListener("pointercancel", end);
  pad.addEventListener("contextmenu", (e) => e.preventDefault());

  const KEYS = { ArrowUp: "up", KeyW: "up", ArrowDown: "down", KeyS: "down",
                 ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right" };
  const keydown = (e) => {
    const dir = KEYS[e.code];
    if (!dir || e.repeat) return;
    e.preventDefault();
    pb.send({ dir });
  };
  window.addEventListener("keydown", keydown);

  // --- Anzeige -----------------------------------------------------------------------------
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  pb.on("view", (v) => {
    ui.querySelector(".snk-points").textContent = v.points;
    ui.querySelector(".snk-time").textContent = `${Math.floor(v.time_left / 60)}:${String(v.time_left % 60).padStart(2, "0")}`;
    ui.querySelector(".snk-round").textContent = `${v.round}/${v.rounds}`;
    const msg = ui.querySelector(".snk-msg");
    let text = "";
    if (v.pause && v.place) text = `Platz ${v.place} in dieser Runde – gleich geht's weiter.`;
    else if (!v.alive) text = `Angestoßen, die Hälfte der Rundenpunkte ist weg. Neustart in ${v.respawn_in || 1} s.`;
    msg.hidden = !text;
    msg.textContent = text;
    pad.classList.toggle("dead", !v.alive && !v.pause);
    ui.querySelector(".snk-table").innerHTML = v.table.map((r) =>
      `<li class="${r.me ? "me" : ""}"><span class="snk-c" style="background:${r.color}"></span>${esc(r.name)}<b>${r.points}</b></li>`).join("");
  });

  pb.layout.lockPortrait();
  pb.wakeLock();
  cleanup = [() => window.removeEventListener("keydown", keydown)];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
