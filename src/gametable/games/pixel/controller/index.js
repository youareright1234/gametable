// Pixel-Leinwand-Controller. Zwei Arten zu malen, umschaltbar:
// Daumen: wie bei Snake irgendwo auflegen und schieben, der Leuchtpunkt fährt über den Tisch und malt.
//   Kurz tippen schaltet den Stift an/aus. Sendet {move: "up"|…|null}, {pen: 1}.
// Raster: das Bild auf dem Handy, Finger malt direkt. Sendet {paint: [[c, r], …]} in eigener Sicht.
// Farben und Radierer oben, {color: i}. Am PC: Pfeiltasten bewegen, Leertaste = Stift.

const DEAD_PX = 22, MAX_PX = 56, TAP_PX = 12, TAP_MS = 250;
const ERASER = -1;
const MODE_KEY = "gt_pixel_ctrl";

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  let mode = "thumb";
  try { mode = localStorage.getItem(MODE_KEY) === "grid" ? "grid" : "thumb"; } catch { /* egal */ }

  const ui = document.createElement("div");
  ui.className = "pxl";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="pxl-colors"></div>
    <div class="pxl-tools">
      <button class="pxl-tool pxl-mode" type="button"></button>
      <button class="pxl-tool pxl-pen" type="button"></button>
      <button class="pxl-tool pxl-clear" type="button">Alles löschen</button>
    </div>
    <div class="pxl-pad">
      <div class="pxl-thumb-hint"><strong>Daumen auflegen und schieben</strong><span>Der Punkt fährt über den Tisch und malt. Kurz tippen: Stift an/aus.</span></div>
      <canvas class="pxl-grid"></canvas>
      <div class="pxl-ring" hidden><div class="pxl-knob"></div></div>
    </div>`;
  root.append(ui);

  const pad = ui.querySelector(".pxl-pad");
  const gridEl = ui.querySelector(".pxl-grid");
  const ring = ui.querySelector(".pxl-ring");
  const knob = ui.querySelector(".pxl-knob");
  const penBtn = ui.querySelector(".pxl-pen");
  const modeBtn = ui.querySelector(".pxl-mode");
  const colorsEl = ui.querySelector(".pxl-colors");

  let rows = [];            // Bild aus eigener Sicht, je Feld "." oder Palette-Index
  let palette = [];
  let color = 0, pen = true;

  // --- Farben ------------------------------------------------------------------------------
  const drawColors = () => {
    colorsEl.innerHTML = palette.map((c, i) =>
      `<button type="button" class="pxl-swatch ${i === color ? "on" : ""}" data-color="${i}" style="background:${c}" aria-label="Farbe ${i + 1}"></button>`).join("")
      + `<button type="button" class="pxl-swatch eraser ${color === ERASER ? "on" : ""}" data-color="${ERASER}" aria-label="Radierer">⌫</button>`;
  };
  colorsEl.addEventListener("click", (e) => {
    const b = e.target.closest("[data-color]");
    if (!b) return;
    color = Number(b.dataset.color);
    pb.send({ color });
    drawColors();
  });

  // --- Modus -------------------------------------------------------------------------------
  const applyMode = () => {
    pad.dataset.mode = mode;
    modeBtn.textContent = mode === "thumb" ? "Steuerung: Daumen" : "Steuerung: Raster";
    penBtn.hidden = mode !== "thumb";
    pb.send({ cursor: mode === "thumb" });   // Leuchtpunkt nur bei der Daumen-Steuerung
    if (mode === "grid") drawGrid();
  };
  modeBtn.addEventListener("click", () => {
    mode = mode === "thumb" ? "grid" : "thumb";
    try { localStorage.setItem(MODE_KEY, mode); } catch { /* egal */ }
    applyMode();
  });
  penBtn.addEventListener("click", () => pb.send({ pen: 1 }));
  ui.querySelector(".pxl-clear").addEventListener("click", () => {
    if (confirm("Die ganze Leinwand löschen? Das gilt für alle.")) pb.send({ clear: 1 });
  });

  // --- Raster ------------------------------------------------------------------------------
  function drawGrid() {
    const h = rows.length, w = rows[0]?.length ?? 0;
    if (!w || mode !== "grid") return;
    const dpr = window.devicePixelRatio || 1;
    const box = pad.getBoundingClientRect();
    const cell = Math.floor(Math.min(box.width / w, box.height / h));
    gridEl.style.width = `${cell * w}px`;
    gridEl.style.height = `${cell * h}px`;
    gridEl.width = cell * w * dpr;
    gridEl.height = cell * h * dpr;
    const ctx = gridEl.getContext("2d");
    const s = cell * dpr;
    ctx.fillStyle = "#090b12";
    ctx.fillRect(0, 0, gridEl.width, gridEl.height);
    rows.forEach((line, r) => {
      for (let c = 0; c < w; c++) {
        ctx.fillStyle = line[c] === "." ? "#1f2536" : palette[Number(line[c])];
        ctx.fillRect(c * s + 1, r * s + 1, s - 2, s - 2);
      }
    });
  }

  const cellAt = (e) => {
    const r = gridEl.getBoundingClientRect();
    const h = rows.length, w = rows[0]?.length ?? 0;
    const c = Math.floor((e.clientX - r.left) / r.width * w), row = Math.floor((e.clientY - r.top) / r.height * h);
    return c >= 0 && c < w && row >= 0 && row < h ? [c, row] : null;
  };
  let queue = [], frame = 0;
  const flush = () => {
    frame = 0;
    if (queue.length) pb.send({ paint: queue.splice(0, 40) });
    if (queue.length) frame = requestAnimationFrame(flush);
  };
  const paintCell = ([c, r]) => {
    const line = rows[r];
    rows[r] = line.slice(0, c) + (color === ERASER ? "." : color) + line.slice(c + 1);   // sofort anzeigen
    queue.push([c, r]);
    if (!frame) frame = requestAnimationFrame(flush);
  };
  const paintLine = (a, b) => {           // Lücken bei schnellem Ziehen füllen
    const n = Math.max(Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1]));
    for (let i = 1; i <= n; i++) {
      paintCell([Math.round(a[0] + (b[0] - a[0]) * i / n), Math.round(a[1] + (b[1] - a[1]) * i / n)]);
    }
  };

  // --- Gesten ------------------------------------------------------------------------------
  let g = null;
  const showRing = (x, y) => {
    const r = pad.getBoundingClientRect();
    ring.style.left = `${x - r.left}px`;
    ring.style.top = `${y - r.top}px`;
    ring.hidden = false;
  };
  const setMove = (dir) => {
    if (dir === g.last) return;
    g.last = dir;
    g.moved = g.moved || Boolean(dir);
    pb.send({ move: dir });
    if (dir) pb.vibrate?.(10);
  };
  pad.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    pad.setPointerCapture?.(e.pointerId);
    g = { id: e.pointerId, ox: e.clientX, oy: e.clientY, x0: e.clientX, y0: e.clientY, t0: performance.now(), last: null, moved: false, cell: null };
    if (mode === "grid") {
      g.cell = cellAt(e);
      if (g.cell) { paintCell(g.cell); drawGrid(); }
      return;
    }
    showRing(e.clientX, e.clientY);
    knob.style.transform = "translate(-50%, -50%)";
  });
  pad.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id) return;
    if (mode === "grid") {
      const cell = cellAt(e);
      if (cell && (!g.cell || cell[0] !== g.cell[0] || cell[1] !== g.cell[1])) {
        if (g.cell) paintLine(g.cell, cell); else paintCell(cell);
        g.cell = cell;
        drawGrid();
      }
      return;
    }
    let dx = e.clientX - g.ox, dy = e.clientY - g.oy;
    const dist = Math.hypot(dx, dy);
    if (dist > MAX_PX) {
      g.ox = e.clientX - (dx / dist) * MAX_PX;
      g.oy = e.clientY - (dy / dist) * MAX_PX;
      dx = e.clientX - g.ox;
      dy = e.clientY - g.oy;
      showRing(g.ox, g.oy);
    }
    knob.style.transform = `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px))`;
    if (Math.hypot(dx, dy) < DEAD_PX) { setMove(null); return; }
    setMove(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "right" : "left") : (dy > 0 ? "down" : "up"));
  });
  const end = (e) => {
    if (!g || e.pointerId !== g.id) return;
    if (mode === "thumb") {
      setMove(null);
      const still = Math.hypot(e.clientX - g.x0, e.clientY - g.y0) < TAP_PX;
      if (!g.moved && still && performance.now() - g.t0 < TAP_MS) pb.send({ pen: 1 });
    }
    g = null;
    ring.hidden = true;
  };
  pad.addEventListener("pointerup", end);
  pad.addEventListener("pointercancel", end);
  pad.addEventListener("contextmenu", (e) => e.preventDefault());

  const KEYS = { ArrowUp: "up", KeyW: "up", ArrowDown: "down", KeyS: "down",
                 ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right" };
  const held = [];
  const keydown = (e) => {
    if (e.code === "Space") { e.preventDefault(); if (!e.repeat) pb.send({ pen: 1 }); return; }
    const dir = KEYS[e.code];
    if (!dir || e.repeat) return;
    e.preventDefault();
    held.push(dir);
    pb.send({ move: dir });
  };
  const keyup = (e) => {
    const dir = KEYS[e.code];
    if (!dir) return;
    held.splice(held.indexOf(dir), 1);
    pb.send({ move: held.at(-1) ?? null });
  };
  window.addEventListener("keydown", keydown);
  window.addEventListener("keyup", keyup);

  // --- Anzeige -----------------------------------------------------------------------------
  pb.on("view", (v) => {
    const first = !palette.length;
    palette = v.palette;
    if (first) color = v.color;
    if (!g || mode !== "grid") rows = v.rows;   // beim Malen nicht die eigene Vorschau überschreiben
    pen = v.pen;
    penBtn.textContent = pen ? "Stift: an" : "Stift: aus";
    if (first) drawColors();
    drawGrid();
  });

  applyMode();
  pb.layout.lockPortrait();
  pb.wakeLock();
  cleanup = [
    () => cancelAnimationFrame(frame),
    () => window.removeEventListener("keydown", keydown),
    () => window.removeEventListener("keyup", keyup),
  ];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
