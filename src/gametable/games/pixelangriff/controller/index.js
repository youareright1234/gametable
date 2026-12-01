// Pixelangriff-Controller: blind bedienbar – man schaut auf den Tisch, nicht aufs Handy.
// Die ganze Fläche ist die Steuerung: Daumen irgendwo auflegen = Mitte, ein Stück nach links oder rechts
// schieben fährt das Schiff, solange der Daumen dort bleibt. Loslassen oder zurück zur Mitte = stehen.
// Geschossen wird von selbst (Dauerfeuer). Lässt sich unten abschalten, dann schießt jede neue Berührung
// (auch ein zweiter Finger, während der Daumen steuert). Die Wahl merkt sich das Handy.
// Sendet {axis: -1 | 0 | 1}, {fire: 1}, {autofire: bool}. Am PC: Pfeiltasten links/rechts oder A/D, Leertaste schießt.

const AUTOFIRE_KEY = "gametable.pixelangriff.autofire";

const DEAD_PX = 18;          // so weit muss der Daumen von der Mitte weg, damit das Schiff fährt
const MAX_PX = 56;           // weiter weg: die Mitte wandert mit, damit die Gegenrichtung schnell geht

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "pxa";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="pxa-head">
      <div class="pxa-box"><div class="pxa-k">Punkte</div><div class="pxa-v pxa-score">0</div></div>
      <div class="pxa-box"><div class="pxa-k">Leben</div><div class="pxa-v pxa-lives">–</div></div>
      <div class="pxa-box"><div class="pxa-k pxa-third-k">Welle</div><div class="pxa-v pxa-third">–</div></div>
    </div>
    <div class="pxa-pad">
      <div class="pxa-hint">
        <strong class="pxa-big">Gleich geht's los</strong>
        <span class="pxa-small"></span>
      </div>
      <div class="pxa-ring" hidden><div class="pxa-knob"></div></div>
    </div>
    <button type="button" class="pxa-auto" aria-pressed="true">Dauerfeuer: <b>an</b></button>
    <ol class="pxa-table"></ol>`;
  root.append(ui);

  const pad = ui.querySelector(".pxa-pad");
  const ring = ui.querySelector(".pxa-ring");
  const knob = ui.querySelector(".pxa-knob");
  const big = ui.querySelector(".pxa-big");
  const small = ui.querySelector(".pxa-small");

  // --- Dauerfeuer an/aus ---------------------------------------------------------------------
  let autofire = true;
  try { autofire = localStorage.getItem(AUTOFIRE_KEY) !== "0"; } catch { /* privates Fenster */ }
  const autoBtn = ui.querySelector(".pxa-auto");
  const showAuto = () => {
    autoBtn.setAttribute("aria-pressed", String(autofire));
    autoBtn.querySelector("b").textContent = autofire ? "an" : "aus";
  };
  autoBtn.addEventListener("click", () => {
    autofire = !autofire;
    try { localStorage.setItem(AUTOFIRE_KEY, autofire ? "1" : "0"); } catch { /* egal */ }
    showAuto();
    pb.send({ autofire });
  });
  showAuto();
  pb.send({ autofire });
  const fire = () => { if (!autofire) pb.send({ fire: 1 }); };

  let axis = 0;
  const setAxis = (a) => {
    if (a === axis) return;
    axis = a;
    pb.send({ axis });
    if (a) pb.vibrate?.(10);
  };

  // --- Daumen-Schieber -----------------------------------------------------------------------
  let g = null;   // {id, ox, oy}
  const showRing = (x, y) => {
    const r = pad.getBoundingClientRect();
    ring.style.left = `${x - r.left}px`;
    ring.style.top = `${y - r.top}px`;
    ring.hidden = false;
  };
  pad.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    fire();                             // ohne Dauerfeuer: jede neue Berührung schießt
    if (g) return;                      // zweiter Finger: nur schießen, der Daumen steuert weiter
    pad.setPointerCapture?.(e.pointerId);
    g = { id: e.pointerId, ox: e.clientX, oy: e.clientY };
    showRing(e.clientX, e.clientY);
    knob.style.transform = "translate(-50%, -50%)";
  });
  pad.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id) return;
    let dx = e.clientX - g.ox;
    if (Math.abs(dx) > MAX_PX) {        // Mitte zieht hinterher
      g.ox = e.clientX - Math.sign(dx) * MAX_PX;
      dx = e.clientX - g.ox;
      showRing(g.ox, g.oy);
    }
    knob.style.transform = `translate(calc(-50% + ${dx}px), -50%)`;
    setAxis(Math.abs(dx) < DEAD_PX ? 0 : Math.sign(dx));
  });
  const end = (e) => {
    if (!g || e.pointerId !== g.id) return;
    g = null;
    ring.hidden = true;
    setAxis(0);
  };
  pad.addEventListener("pointerup", end);
  pad.addEventListener("pointercancel", end);
  pad.addEventListener("contextmenu", (e) => e.preventDefault());

  const KEYS = { ArrowLeft: -1, KeyA: -1, ArrowRight: 1, KeyD: 1 };
  const held = new Set();
  const keyAxis = () => (held.has(1) ? 1 : 0) - (held.has(-1) ? 1 : 0);
  const keydown = (e) => {
    if (e.code === "Space") {
      e.preventDefault();
      if (!e.repeat) fire();
      return;
    }
    const k = KEYS[e.code];
    if (!k) return;
    e.preventDefault();
    held.add(k);
    setAxis(keyAxis());
  };
  const keyup = (e) => {
    const k = KEYS[e.code];
    if (!k) return;
    held.delete(k);
    setAxis(keyAxis());
  };
  window.addEventListener("keydown", keydown);
  window.addEventListener("keyup", keyup);

  // --- Anzeige -----------------------------------------------------------------------------
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  pb.on("view", (v) => {
    // Im Countdown verwirft der Tisch Eingaben: Einstellung nachschicken, bis das Spiel sie kennt
    if (typeof v.autofire === "boolean" && v.autofire !== autofire) pb.send({ autofire });
    ui.querySelector(".pxa-score").textContent = v.score;
    ui.querySelector(".pxa-lives").textContent = v.lives == null ? "–" : "♥".repeat(Math.max(0, v.lives)) || "0";
    const third = ui.querySelector(".pxa-third");
    if (v.solo && !v.my_turn) {
      ui.querySelector(".pxa-third-k").textContent = "Rekord";
      third.textContent = v.best ?? "–";
    } else {
      ui.querySelector(".pxa-third-k").textContent = "Welle";
      third.textContent = v.wave ?? "–";
    }
    if (v.my_turn) {
      if (v.phase === "ready") { big.textContent = "Du bist dran!"; small.textContent = "Daumen auflegen und nach links oder rechts schieben."; }
      else if (v.phase === "over") { big.textContent = "Game Over"; small.textContent = `${v.score} Punkte`; }
      else {
        big.textContent = "Daumen auflegen";
        small.textContent = autofire ? "und schieben – geschossen wird von selbst." : "und schieben – jede neue Berührung schießt.";
      }
    } else if (v.played) {
      big.textContent = "Fertig!";
      small.textContent = `${v.score} Punkte – schau den anderen zu.`;
    } else {
      big.textContent = `${v.active} ist dran`;
      small.textContent = "Du kommst noch.";
    }
    pad.classList.toggle("mine", v.my_turn);
    pad.classList.toggle("idle", !v.my_turn);
    if (!v.my_turn && axis) setAxis(0);
    ui.querySelector(".pxa-table").innerHTML = v.solo ? "" : v.table.map((r) =>
      `<li class="${r.me ? "me" : ""} ${r.active ? "act" : ""}"><span class="pxa-c" style="background:${r.color}"></span>${esc(r.name)}<b>${r.points}</b></li>`).join("");
  });

  pb.layout.lockPortrait();
  pb.wakeLock();
  cleanup = [() => window.removeEventListener("keydown", keydown), () => window.removeEventListener("keyup", keyup)];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
